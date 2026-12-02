from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from ispra_idrogeo import IdroGEO
from ispra_idrogeo.calibration import (
    CALIBRATION_KEYS,
    MIN_PER_REGION,
    CalibrationLandslide,
    build_calibration_set,
    calibration_set,
)
from ispra_idrogeo.dated import RECORD_KEYS, DatedLandslide
from ispra_idrogeo.triggers import Trigger


def _dated(**kw: Any) -> DatedLandslide:
    base: dict[str, Any] = {
        "source": "iffi",
        "id": "x",
        "lon": None,
        "lat": None,
        "start": date(2020, 1, 1),
        "end": date(2020, 1, 1),
        "time": None,
        "precision": "day",
        "interval_days": 1,
        "position_m": None,
        "movement": 4,
        "region": 7,
        "province": None,
        "municipality": None,
        "main_event": None,
        "citation": "c",
    }
    return DatedLandslide(**{**base, **kw})


def _t(uid: str, label: Any, rain_only: bool = False, codes: tuple[str, ...] = ()) -> Trigger:
    return Trigger(uid, label, rain_only, codes)


STATED = {
    "rain": _t("rain", "rain", True, ("11",)),
    "mixed": _t("mixed", "rain", False, ("11", "18")),
    "quake": _t("quake", "earthquake", codes=("22",)),
    "said-nothing": _t("said-nothing", "unknown"),
}


def test_three_groups_and_nothing_dropped_silently() -> None:
    found = [
        _dated(id="rain"),
        _dated(id="mixed", region=9),
        _dated(id="quake"),
        _dated(id="said-nothing"),
        _dated(id="not-in-the-list"),
        _dated(source="eventi", id="rain", position_m=100),  # an event: no cause, same id
        _dated(id="year", start=date(2020, 1, 1), end=date(2020, 12, 31), interval_days=366),
    ]
    got = build_calibration_set(found, STATED, drop_twins=False)
    assert [c.landslide.id for c in got.landslides] == ["mixed", "rain"]
    assert sorted((c.landslide.source, c.landslide.id) for c in got.unknown) == [
        ("eventi", "rain"),
        ("iffi", "not-in-the-list"),
        ("iffi", "said-nothing"),
    ]
    assert [c.landslide.id for c in got.excluded] == ["quake"]
    # the interval is left out by the precision, before any group
    assert got.criteria["dated"] == 7
    assert got.criteria["max_interval_days"] == 1 and got.criteria["labels"] == ["rain"]

    strict = build_calibration_set(found, STATED, rain_only=True, drop_twins=False)
    assert [c.landslide.id for c in strict.landslides] == ["rain"]
    assert {c.landslide.id for c in strict.excluded} == {"mixed", "quake"}

    both = build_calibration_set(found, STATED, labels=("earthquake", "rain"), drop_twins=False)
    assert len(both.landslides) == 3 and not both.excluded
    assert both.criteria["labels"] == ["rain", "earthquake"]


def test_the_count_per_region_reports_the_thin_ones() -> None:
    found = [_dated(id="rain"), _dated(id="mixed", region=9), _dated(id="?", region=None)]
    got = build_calibration_set(found, STATED, min_per_region=1, drop_twins=False)
    assert [(r.region, r.name, r.landslides, r.unknown, r.enough) for r in got.by_region] == [
        (7, "Liguria", 1, 0, True),
        (9, "Toscana", 1, 0, True),
        (None, None, 0, 1, False),
    ]
    assert got.too_few == (None,)
    assert build_calibration_set(found, STATED, drop_twins=False).too_few == (7, 9, None)
    assert MIN_PER_REGION == 3
    plain = json.loads(json.dumps(got.as_dict()))
    assert plain["counts"] == {"landslides": 2, "unknown": 1, "excluded": 0}
    assert plain["too_few"] == [None]
    assert plain["by_region"][0] == {
        "region": 7,
        "name": "Liguria",
        "landslides": 1,
        "unknown": 0,
        "excluded": 0,
        "enough": True,
    }
    assert list(plain["landslides"][0]) == list(CALIBRATION_KEYS)


def test_a_plain_record_extends_the_dated_one() -> None:
    c = CalibrationLandslide(_dated(id="rain"), "rain", True, ("11", "12"))
    record = c.as_dict()
    assert CALIBRATION_KEYS[: len(RECORD_KEYS)] == RECORD_KEYS
    assert list(record) == list(CALIBRATION_KEYS)
    assert (record["trigger"], record["rain_only"], record["trigger_codes"]) == (
        "rain",
        True,
        ["11", "12"],
    )
    assert record["start"] == "2020-01-01"


def test_filters_and_movements() -> None:
    found = [
        _dated(id="rain", movement=1),
        _dated(id="mixed", region=9, start=date(2024, 5, 1), end=date(2024, 5, 1)),
    ]
    assert [
        c.landslide.id for c in build_calibration_set(found, STATED, movements={4}).landslides
    ] == ["mixed"]
    assert [
        c.landslide.id
        for c in build_calibration_set(found, STATED, since=date(2023, 1, 1)).landslides
    ] == ["mixed"]
    assert [c.landslide.id for c in build_calibration_set(found, STATED, region=7).landslides] == [
        "rain"
    ]
    got = build_calibration_set(found, STATED, movements=[4, 2])
    assert got.criteria["movements"] == [2, 4]
    # IFFI states no accuracy of its points: asking for one leaves every record out
    assert not build_calibration_set(found, STATED, max_position_m=1000).landslides


def test_twins_keep_the_one_that_states_a_trigger() -> None:
    here = {"lon": 9.0, "lat": 44.4}
    found = [
        _dated(id="rain", **here),
        _dated(source="eventi", id="E1", position_m=0, **here),
        _dated(id="not-in-the-list", start=date(2021, 3, 3), end=date(2021, 3, 3), **here),
        _dated(
            source="eventi",
            id="E2",
            position_m=0,
            start=date(2021, 3, 3),
            end=date(2021, 3, 3),
            **here,
        ),
    ]
    got = build_calibration_set(found, STATED)
    assert [(c.landslide.source, c.landslide.id) for c in got.landslides] == [("iffi", "rain")]
    assert [(c.landslide.source, c.landslide.id) for c in got.unknown] == [("eventi", "E2")]
    assert got.criteria["twins_dropped"] == 2
    every = build_calibration_set(found, STATED, drop_twins=False)
    assert len(every.landslides) + len(every.unknown) == 4


def test_bad_options() -> None:
    with pytest.raises(ValueError, match="unknown"):
        build_calibration_set([], {}, labels=("unknown",))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="labels"):
        build_calibration_set([], {}, labels=())
    with pytest.raises(ValueError, match="min_per_region"):
        build_calibration_set([], {}, min_per_region=-1)
    empty = build_calibration_set([], {})
    assert empty.by_region == () and empty.too_few == () and not empty.landslides


async def test_calibration_set_reads_dates_and_triggers(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/frana/searchfilter"
        if request.url.params["select"] == "id_frana,cause":
            return httpx.Response(
                200,
                json=[
                    {"id_frana": "1", "cause": [{"codice": "11", "innescante": True}]},
                    {"id_frana": "2", "cause": [{"codice": "22", "innescante": "true"}]},
                ],
            )
        return httpx.Response(
            200,
            json=[
                {"id_frana": "1", "data_certa": "2019-11-12", "regione": 18},
                {"id_frana": "2", "data_certa": "2019-11-13", "regione": 18},
                {"id_frana": "3", "data_certa": "2019-11-14", "regione": 18},
                {"id_frana": "4", "data_incerta_min": "1979", "regione": 18},
            ],
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with IdroGEO(client, api_url="https://idrogeo.isprambiente.it/api/") as idrogeo:
        got = await calibration_set(idrogeo, sources=["iffi"], directory=tmp_path)
    await client.aclose()
    assert [c.landslide.id for c in got.landslides] == ["1"]
    assert [c.landslide.id for c in got.excluded] == ["2"]
    assert [c.landslide.id for c in got.unknown] == ["3"]
    assert got.criteria["sources"] == ["iffi"] and got.criteria["dated"] == 4
    assert [(r.region, r.landslides, r.unknown, r.excluded) for r in got.by_region] == [
        (18, 1, 1, 1)
    ]
