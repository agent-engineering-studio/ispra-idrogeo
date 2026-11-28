import io
import json
import math
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from ispra_idrogeo import IdroGEO, opendata
from ispra_idrogeo.dated import (
    END_OF_DAY,
    IFFI_FIELDS,
    RECORD_KEYS,
    DatedLandslide,
    as_record,
    dated_landslides,
    distance_m,
    from_event,
    from_iffi,
    instant_utc,
    parse_period,
    select,
    summary,
    twin_records,
    twins,
    utm32n_to_lonlat,
)

TODAY = date(2026, 11, 22)
#: Where the events of these tests are: the point of `_event`, in degrees.
E1_AT = utm32n_to_lonlat(500000.0, 4500000.0)


def test_parse_period() -> None:
    assert parse_period("2019-05-12", TODAY) == (date(2019, 5, 12), date(2019, 5, 12), None)
    assert parse_period("1996-01-15T17:00:00", TODAY) == (
        date(1996, 1, 15),
        date(1996, 1, 15),
        "17:00",
    )
    # the day as written, whatever the zone; midnight is no time
    assert parse_period("2021-03-01T00:00:00+01:00", TODAY) == (
        date(2021, 3, 1),
        date(2021, 3, 1),
        None,
    )
    assert parse_period("1983-07", TODAY) == (date(1983, 7, 1), date(1983, 7, 31), None)
    assert parse_period("2024-02", TODAY) == (date(2024, 2, 1), date(2024, 2, 29), None)
    assert parse_period("1979", TODAY) == (date(1979, 1, 1), date(1979, 12, 31), None)
    for impossible in ("", "n.d.", "0999-01-01", "7970-01-01", "2026-11-23", "2023-13-01", None):
        assert parse_period(impossible, TODAY) is None, impossible


def test_from_iffi() -> None:
    row = {
        "id_frana": "0017680500",
        "data_certa": "1998-05-05T16:00:00",
        "point": [14.6, 40.8],
        "tipo_movimento": 5,
        "regione": 15,
        "provincia": 65,
        "comune": 65135,
    }
    sarno = from_iffi(row, TODAY)
    assert sarno is not None
    assert (sarno.precision, sarno.time, sarno.interval_days) == ("hour", "16:00", 1)
    assert (sarno.lon, sarno.lat, sarno.position_m) == (14.6, 40.8, None)
    assert (sarno.region, sarno.municipality, sarno.movement) == (15, 65135, 5)
    assert "CC BY-SA 4.0" in sarno.citation and sarno.main_event is None

    interval = from_iffi({"data_incerta_min": "1977-05", "data_incerta_max": "1977-06"}, TODAY)
    assert interval is not None
    assert (interval.start, interval.end, interval.precision) == (
        date(1977, 5, 1),
        date(1977, 6, 30),
        "interval",
    )
    assert interval.interval_days == 61 and interval.lon is None
    only_max = from_iffi({"data_incerta_max": "2000-10-16", "regione": "x"}, TODAY)
    assert only_max is not None and only_max.precision == "day" and only_max.region is None
    assert from_iffi({"data_certa": None, "data_incerta_min": "n.d."}, TODAY) is None


def _event(**props: Any) -> dict[str, Any]:
    geometry = props.pop("geometry", {"type": "Point", "coordinates": [500000.0, 4500000.0]})
    return {"type": "Feature", "geometry": geometry, "properties": props}


def test_from_event() -> None:
    event = from_event(
        _event(
            uid="EIT202500009",
            data_certa="2025-01-21T00:00",
            accuratezza_posizione="100",
            evento_principale="SI",
            tipo_movimento=1,
            regione=19,
        ),
        TODAY,
    )
    assert event is not None
    assert (event.source, event.precision, event.position_m, event.main_event) == (
        "eventi",
        "day",
        100,
        True,
    )
    assert event.lon == pytest.approx(9.0) and event.lat == pytest.approx(40.65, abs=0.01)
    assert "eventi" in event.citation
    other = from_event(_event(data_certa="2020-12-27T10:50:00+01:00", geometry=None), TODAY)
    assert other is not None
    assert (other.time, other.lon, other.position_m, other.main_event) == (
        "10:50",
        None,
        None,
        None,
    )
    assert from_event(_event(data_certa=None), TODAY) is None
    assert from_event({"properties": None}, TODAY) is None


def _dated(**kw: Any) -> DatedLandslide:
    base: dict[str, Any] = {
        "source": "eventi",
        "id": "x",
        "lon": None,
        "lat": None,
        "start": date(2020, 1, 1),
        "end": date(2020, 1, 1),
        "time": None,
        "precision": "day",
        "interval_days": 1,
        "position_m": 0,
        "movement": None,
        "region": 7,
        "province": None,
        "municipality": None,
        "main_event": None,
        "citation": "c",
    }
    return DatedLandslide(**{**base, **kw})


def test_select_and_summary() -> None:
    found = [
        _dated(id="a"),
        _dated(
            id="b",
            start=date(2017, 1, 1),
            end=date(2017, 12, 31),
            interval_days=365,
            precision="interval",
            source="iffi",
            position_m=None,
            region=9,
        ),
        _dated(id="c", start=date(2023, 5, 1), end=date(2023, 5, 1), position_m=10_000),
    ]

    def ids(rows: list[DatedLandslide]) -> list[str]:
        return [d.id for d in rows]

    assert ids(select(found, since=date(2018, 1, 1))) == ["a", "c"]
    assert ids(select(found, until=date(2020, 1, 1))) == ["b"]
    assert ids(select(found, region=9)) == ["b"]
    assert ids(select(found, max_interval_days=1)) == ["a", "c"]
    assert ids(select(found, max_position_m=1000)) == ["a"]  # IFFI states no accuracy
    counts = summary(found)
    assert counts["total"] == 3 and counts["by_source"] == {"eventi": 2, "iffi": 1}
    assert counts["by_position_m"] == {"0": 1, "10000": 1, "not stated": 1}
    assert counts["by_year"] == {"2017": 1, "2020": 1, "2023": 1}
    assert found[0].as_dict()["start"] == "2020-01-01"


def test_a_record_is_plain_and_its_keys_are_a_contract() -> None:
    import json

    from ispra_idrogeo.dated import RECORD_KEYS

    one = from_event(
        _event(data_certa="2020-10-03T14:30", accuratezza_posizione="1000", regione=7), TODAY
    )
    assert one is not None
    record = one.as_dict()
    # what another library reads without knowing DatedLandslide
    assert tuple(record) == RECORD_KEYS
    assert {
        "source",
        "id",
        "lon",
        "lat",
        "start",
        "end",
        "time",
        "precision",
        "interval_days",
        "position_m",
        "region",
    } <= set(RECORD_KEYS)
    assert all(type(v) in (str, int, float, bool, type(None)) for v in record.values())
    assert json.loads(json.dumps(record)) == record


def test_twins_are_the_same_landslide_in_both_sources() -> None:
    day = date(2023, 5, 16)
    here = {"lon": 12.0, "lat": 44.0, "start": day, "end": day}
    found = [
        _dated(source="iffi", id="I1", position_m=None, **here),
        _dated(id="E-far", **{**here, "lat": 44.008}),  # about 890 m north
        _dated(
            id="E-near", **{**here, "lat": 44.001, "start": date(2023, 5, 17)}
        ),  # 110 m, next day
        _dated(
            source="iffi", id="I2", position_m=None, **{**here, "lat": 44.0011}
        ),  # E-near is taken
        _dated(id="E-late", **{**here, "start": date(2023, 5, 19)}),  # three days after
        _dated(id="E-away", **{**here, "lon": 12.02}),  # 1.6 km east
        _dated(id="E-nowhere", **{**here, "lon": None, "lat": None}),
        _dated(  # an interval says too little to call it the same landslide
            source="iffi",
            id="I-year",
            position_m=None,
            precision="interval",
            interval_days=365,
            **{**here, "start": date(2023, 1, 1), "end": date(2023, 12, 31)},
        ),
    ]
    pairs = twins(found)
    assert [(a.id, b.id) for a, b in pairs] == [("I2", "E-near"), ("I1", "E-far")]  # nearest first
    assert all(a.source == "iffi" and b.source == "eventi" for a, b in pairs)
    assert [(a.id, b.id) for a, b in twins(found, max_distance_m=500)] == [("I2", "E-near")]
    assert [(a.id, b.id) for a, b in twins(found, max_days=0)] == [("I2", "E-far")]
    assert twins(found[1:3]) == []  # two events are never twins
    assert distance_m(found[0], found[1]) == pytest.approx(885, abs=1)
    assert distance_m(found[0], found[6]) is None  # no point, no distance
    for bad in ({"max_distance_m": -1}, {"max_days": -1}):
        with pytest.raises(ValueError):
            twins(found, **bad)
    # the same rule on plain records: the same pairs, whatever the classes
    records = [d.as_dict() for d in found]
    for options in ({}, {"max_distance_m": 500}, {"max_days": 0}):
        plain = {frozenset((a["id"], b["id"])) for a, b in twin_records(records, **options)}
        assert plain == {frozenset((a.id, b.id)) for a, b in twins(found, **options)}


def test_twin_records_of_any_catalogue() -> None:
    def record(source: str, uid: str, day: Any, lat: float, **more: Any) -> dict[str, Any]:
        base = {"source": source, "id": uid, "lon": 12.0, "lat": lat, "start": day, "end": day}
        return base | more

    found = [
        record("franeitalia", "F1", "2019-11-03", 44.0),
        record("italica", "T1", "2019-11-03", 44.002),  # 220 m from F1
        record("italica", "T2", "2019-11-04", 44.0005),  # 55 m from F1, the day after
        record("franeitalia", "F2", "2019-11-03", 44.0021),  # 11 m from T1, same catalogue as F1
        record("rer", "R1", date(2019, 11, 3), 44.05),  # dates work too; 5 km away
        record("rer", "R2", "2019-11-01", 44.0, end="2019-11-30"),  # an interval
        {"source": "rer", "id": "R3", "lon": None, "lat": None, "start": "2019-11-03"},
        # interval_days wins over the two dates when a record has it
        record("rer", "R4", "2019-11-03", 44.0, interval_days=30),
    ]
    pairs = twin_records(found)
    # nearest first; in a pair, the one that came first in the list
    assert [(a["id"], b["id"]) for a, b in pairs] == [("T1", "F2"), ("F1", "T2")]
    assert pairs[0][0] is found[1]  # the records themselves, not copies
    assert [(a["id"], b["id"]) for a, b in twin_records(found, max_days=0)] == [("T1", "F2")]
    assert twin_records(found, max_distance_m=5) == []
    assert twin_records(found[:1] + found[3:4]) == []  # one catalogue has no twins of its own
    for bad in ({"max_distance_m": -1}, {"max_days": -1}):
        with pytest.raises(ValueError):
            twin_records(found, **bad)


def test_the_instant_of_a_landslide() -> None:
    # a time is the time in Rome: 14:30 in summer time is 12:30 UTC
    timed = _dated(start=date(2020, 10, 3), end=date(2020, 10, 3), time="14:30", precision="hour")
    assert instant_utc(timed) == datetime(2020, 10, 3, 12, 30, tzinfo=UTC)
    assert instant_utc(timed.as_dict()) == instant_utc(timed)
    # no time: the end of its day in Rome, 22:00 UTC in summer and 23:00 in winter
    summer = _dated(start=date(2020, 10, 3), end=date(2020, 10, 3))
    assert instant_utc(summer) == datetime(2020, 10, 3, 22, 0, tzinfo=UTC)
    winter = {"start": "2020-12-27", "end": "2020-12-27", "time": None}
    assert instant_utc(winter) == datetime(2020, 12, 27, 23, 0, tzinfo=UTC)
    # an interval: the end of its last day
    year = {"start": "1979-01-01", "end": "1979-12-31"}
    assert instant_utc(year) == datetime(1979, 12, 31, 23, 0, tzinfo=UTC)
    # the day the clocks go back has 25 hours: its end is still the next midnight in Rome
    assert instant_utc({"start": "2020-10-25", "end": "2020-10-25"}) == datetime(
        2020, 10, 25, 23, 0, tzinfo=UTC
    )
    assert instant_utc(summer).tzinfo is UTC


def test_utm_matches_proj_across_italy() -> None:
    duckdb = pytest.importorskip("duckdb")
    db = duckdb.connect()
    try:
        db.execute("LOAD spatial")
    except duckdb.Error:  # pragma: no cover - first run on a new machine
        db.execute("INSTALL spatial")
        db.execute("LOAD spatial")
    db.execute("SET geometry_always_xy = true")
    for lon, lat in ((7.3, 45.7), (12.33, 45.44), (14.63, 40.82), (18.17, 40.35), (12.6, 35.5)):
        x, y = db.execute(
            "SELECT ST_X(p), ST_Y(p) FROM "
            "(SELECT ST_Transform(ST_Point(?, ?), 'EPSG:4326', 'EPSG:32632') AS p)",
            [lon, lat],
        ).fetchone()
        back_lon, back_lat = utm32n_to_lonlat(x, y)
        metres = math.hypot(
            (back_lon - lon) * 111_320 * math.cos(math.radians(lat)), (back_lat - lat) * 110_540
        )
        assert metres < 0.01, (lon, lat, metres)


def _geojson_zip(features: list[dict[str, Any]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("eventi_ispra_opendata.json", json.dumps({"features": features}))
    return buffer.getvalue()


async def test_dated_landslides_reads_both_sources(tmp_path: Path) -> None:
    events = [
        _event(uid="E1", data_certa="2024-10-10", accuratezza_posizione="Esatta", regione=18),
        _event(uid="E2", data_certa=None),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/frana/searchfilter":
            dated = ["data_certa", "data_incerta_min", "data_incerta_max"]
            wanted = "(" + ",".join(f"{f}.not.is.null" for f in dated) + ")"
            assert json.loads(request.content) == {"or": wanted}
            assert request.url.params["select"] == ",".join(IFFI_FIELDS)
            return httpx.Response(
                200,
                json=[
                    {"id_frana": "1", "data_certa": "2019-11-12", "regione": 18},
                    {"id_frana": "2", "data_incerta_min": "1979", "regione": 18},
                    {"id_frana": "3", "data_certa": "7970-01-01"},  # impossible, left out
                    {"id_frana": "4", "data_certa": "2024-10-11", "point": list(E1_AT)},
                ],
            )
        assert request.url.path == "/opendata/eventi/" + opendata("eventi", fmt="geojson").filename
        return httpx.Response(200, content=_geojson_zip(events))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with IdroGEO(client, api_url="https://idrogeo.isprambiente.it/api/") as idrogeo:
        found = await dated_landslides(idrogeo, directory=tmp_path)
        assert [(d.source, d.id) for d in found] == [
            ("iffi", "2"),
            ("iffi", "1"),
            ("eventi", "E1"),
            ("iffi", "4"),
        ]
        assert found[-2].position_m == 0
        # record 4 is event E1, one day apart at the same point: the event stays
        once = await dated_landslides(idrogeo, directory=tmp_path, drop_twins=True)
        assert [(d.source, d.id) for d in once] == [("iffi", "2"), ("iffi", "1"), ("eventi", "E1")]
        recent = await dated_landslides(
            idrogeo, sources=["eventi"], since=date(2020, 1, 1), directory=tmp_path
        )
        assert [d.id for d in recent] == ["E1"]
    await client.aclose()


#: The schema as egms-client 0.11.0 publishes it, read on 28 November 2026 from
#: https://agentengineering.it/egms-client/schema/opendata-record-v2.json
SCHEMA = json.loads(Path(__file__).with_name("opendata-record-v2.json").read_text("utf-8"))
#: The three records egms-client wrote from real landslides with its own copy of the mapping.
EXAMPLES = sorted(Path(__file__).with_name("records-v2").glob("ispra-idrogeo-landslide-*.json"))


def _plain(record: dict[str, Any]) -> dict[str, Any]:
    """The plain record (RECORD_KEYS) an opendata-record/v2 event was written from."""
    source, uid = record["id"].split(":", 1)
    when, values = record["time"], record["values"]
    lon, lat = record["where"]["coordinates"] if record["where"] else (None, None)
    return {
        "source": source,
        "id": uid,
        "lon": lon,
        "lat": lat,
        "start": when["first"],
        "end": when["last"],
        "time": when.get("local_time"),
        "precision": when["precision"],
        "interval_days": when["days"],
        "position_m": record["where_accuracy_m"],
        "movement": values["movement"]["value"],
        "region": values["region"]["value"],
        "province": values["province"]["value"],
        "municipality": values["municipality"]["value"],
        "main_event": values["main_event"]["value"],
        "citation": record["source"]["attribution"],
    }


def test_a_landslide_as_a_record_of_the_shared_schema() -> None:
    import jsonschema

    import ispra_idrogeo

    validator = jsonschema.Draft202012Validator(
        SCHEMA, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER
    )
    assert len(EXAMPLES) == 3
    for path in EXAMPLES:
        theirs = json.loads(path.read_text("utf-8"))
        row = _plain(theirs)
        assert tuple(row) == RECORD_KEYS
        ours = as_record(row)
        validator.validate(ours)
        # the same record, but for our version and the name of the region
        assert ours["made_by"] == {"name": "ispra-idrogeo", "version": ispra_idrogeo.__version__}
        assert ours["values"]["region"].pop("label")
        assert {**ours, "made_by": theirs["made_by"]} == theirs
    kinds = {json.loads(p.read_text("utf-8"))["time"]["precision"] for p in EXAMPLES}
    assert kinds == {"hour", "day", "interval"}

    # from the class, with no point and no area: nothing invented
    bare = _dated(source="iffi", id="I9", position_m=None, region=None)
    record = bare.as_record()
    validator.validate(record)
    assert record == as_record(bare.as_dict())
    assert (record["where"], record["where_accuracy_m"], record["reliability"]) == (None,) * 3
    assert record["values"]["region"] == {"value": None, "scheme": "ISTAT region code"}
    assert record["time"]["convention"] == END_OF_DAY == "end of the day, Europe/Rome"
    assert (
        record["time"]["instant"] == "2020-01-01T23:00:00Z" and "local_time" not in record["time"]
    )
    timed = _dated(start=date(2020, 10, 3), end=date(2020, 10, 3), time="14:30", precision="hour")
    record = timed.as_record()
    validator.validate(record)
    assert record["time"]["instant"] == "2020-10-03T12:30:00Z"
    assert record["time"]["local_time"] == "14:30" and "convention" not in record["time"]
    assert record["values"]["region"]["label"] == "Liguria"
