"""Dated landslides: the IFFI records and events that say *when*, and how precisely.

A rainfall threshold can only be checked on landslides with a date. IdroGEO
has two kinds:

- **IFFI records** (``iter_landslides``): 721,457 landslides, of which 28,076
  have a date: a certain one (``data_certa``, 6,144) or an interval
  (``data_incerta_min`` / ``data_incerta_max``). The other 96% have none.
  Their ``accuratezza_posizione`` says ``esatta`` for every record, so it
  tells nothing: :attr:`DatedLandslide.position_m` is ``None`` for them.
- **Events** (``opendata("eventi")``): about 1,800 dated events, most since
  2018, each with a stated accuracy of its point (exact, 100 m, 1 km, 10 km).
  Most dates give only the day.

:func:`dated_landslides` reads both and gives one list, each landslide with
the precision of its date and of its place, so a study can keep only what it
can trust: ``max_interval_days=1`` keeps dates known to the day,
``max_position_m=1000`` keeps points known to 1 km. Counted on 22 November
2026; the figures above change as ISPRA updates the data.

The open-data events do not carry the IFFI id, so nothing says that an event
and an IFFI record are the same landslide. :func:`twins` pairs the ones that
probably are, by a rule: both dated to the day, at most one day and one
kilometre apart. On 28 November 2026 it found 120 pairs, 115 of them since
2018, among 1,621 IFFI records dated to the day and 1,710 events: the two
sources mostly hold different landslides, and ``drop_twins=True`` keeps a
study from counting those twice.
It is a rule, not a fact: two landslides of the same storm on the same slope
pair too.

:func:`instant_utc` gives the instant a landslide stands for, by one
convention shared by every library of the family: a time is read as
Europe/Rome; a landslide with no time takes the end of its day in Rome. It
is the latest moment the landslide can have happened, so the rain before it
is all the rain that can have caused it.

:func:`twin_records` is the rule of :func:`twins` for plain records of any
catalogue, so an application that joins several has one duplicate rule.

Not here: any date for the 96% that have none. Both sources are CC BY-SA 4.0.
"""

from __future__ import annotations

import calendar
import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, fields
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from ispra_idrogeo.client import IdroGEO
from ispra_idrogeo.grounding import SOURCES
from ispra_idrogeo.sources import BASE_URL, REGION_NAMES, opendata

Source = Literal["iffi", "eventi"]
Precision = Literal["hour", "day", "interval"]

#: The fields read from each IFFI record.
IFFI_FIELDS = (
    "id_frana",
    "data_certa",
    "data_incerta_min",
    "data_incerta_max",
    "point",
    "tipo_movimento",
    "regione",
    "provincia",
    "comune",
)
#: IFFI records with a certain date or an interval, filtered on the server.
_DATED = {
    "or": "(data_certa.not.is.null,data_incerta_min.not.is.null,data_incerta_max.not.is.null)"
}
#: The accuracy classes of the events, in metres (``Esatta`` is 0).
_EVENT_ACCURACY = {"esatta": 0, "100": 100, "1000": 1_000, "10000": 10_000}
_DATE = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2})(?:[T ](\d{2}):(\d{2}))?)?)?")


@dataclass(frozen=True, slots=True)
class DatedLandslide:
    """One landslide with a date, and how far its date and place can be trusted."""

    source: Source
    id: str
    lon: float | None
    lat: float | None
    #: The day, or the first day of the interval.
    start: date
    #: The same day, or the last day of the interval.
    end: date
    #: ``"HH:MM"`` when a time other than 00:00 is written, else ``None``.
    time: str | None
    precision: Precision
    #: Days covered by the date: 1 for a day or an hour.
    interval_days: int
    #: Accuracy of the point in metres (0 = exact) when the source states it.
    position_m: int | None
    movement: int | None
    region: int | None
    province: int | None
    municipality: int | None
    #: Events only: ``True`` for the main event of a series.
    main_event: bool | None
    citation: str

    def as_record(self) -> dict[str, Any]:
        """The landslide as an ``opendata-record/v2`` event: see :func:`as_record`."""
        return as_record(self)

    def as_dict(self) -> dict[str, Any]:
        """The landslide as a plain record: built-in types only, JSON-ready.

        This is the contract for code that must not know this class (another
        library, a table, a file): :data:`RECORD_KEYS` are its keys, and a
        release that removes or renames one is a breaking one. ``lon`` and
        ``lat`` are degrees (WGS84) or ``None``; ``start`` and ``end`` are ISO
        days (``"2020-10-03"``), equal unless ``precision`` is ``"interval"``;
        ``time`` is ``"HH:MM"`` as written by the source, with no time zone, or
        ``None``; ``interval_days`` says how wide the date is and
        ``position_m`` how wide the point is, in metres, ``None`` when the
        source does not state it. ``region``, ``province`` and
        ``municipality`` are ISTAT codes
        (:func:`ispra_idrogeo.sources.region_name` gives the name).
        """
        out = asdict(self)
        out["start"], out["end"] = self.start.isoformat(), self.end.isoformat()
        return out


#: The keys of :meth:`DatedLandslide.as_dict`, in order.
RECORD_KEYS: tuple[str, ...] = tuple(f.name for f in fields(DatedLandslide))


def parse_period(text: Any, today: date | None = None) -> tuple[date, date, str | None] | None:
    """The first and last day a date stands for, and its time if one is written.

    ``"2019-05-12"`` is that day; ``"1983-07"`` the whole month; ``"1979"``
    the whole year. The time is ``"HH:MM"``, or ``None`` at 00:00 or when
    absent; the day is the one written, whatever the time zone. ``None`` for
    an empty or impossible date (before 1000, or starting after ``today``).
    """
    if not isinstance(text, str):
        return None
    match = _DATE.fullmatch(text.strip()) or _DATE.match(text.strip())
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    try:
        y = int(year)
        if day:
            start = end = date(y, int(month), int(day))
        elif month:
            start = date(y, int(month), 1)
            end = date(y, int(month), calendar.monthrange(y, int(month))[1])
        else:
            start, end = date(y, 1, 1), date(y, 12, 31)
    except ValueError:
        return None
    if y < 1000 or start > (today or date.today()):
        return None
    clock = f"{hour}:{minute}" if hour and (hour, minute) != ("00", "00") else None
    return start, end, clock


def from_iffi(row: Mapping[str, Any], today: date | None = None) -> DatedLandslide | None:
    """An IFFI record with a date as a :class:`DatedLandslide`; ``None`` without one."""
    certain = parse_period(row.get("data_certa"), today)
    low = parse_period(row.get("data_incerta_min"), today)
    high = parse_period(row.get("data_incerta_max"), today)
    if certain:
        start, end, clock = certain
    elif low or high:
        first, last = low or high, high or low
        assert first is not None and last is not None
        start, end, clock = min(first[0], last[1]), max(first[0], last[1]), None
    else:
        return None
    precision: Precision = "interval" if start != end else "hour" if clock else "day"
    lon, lat = _xy(row.get("point")) or (None, None)
    return DatedLandslide(
        source="iffi",
        id=str(row.get("id_frana")),
        lon=lon,
        lat=lat,
        start=start,
        end=end,
        time=clock,
        precision=precision,
        interval_days=(end - start).days + 1,
        position_m=None,  # IFFI says "esatta" for every record
        movement=_int(row.get("tipo_movimento")),
        region=_int(row.get("regione")),
        province=_int(row.get("provincia")),
        municipality=_int(row.get("comune")),
        main_event=None,
        citation=SOURCES["iffi"],
    )


def from_event(feature: Mapping[str, Any], today: date | None = None) -> DatedLandslide | None:
    """A GeoJSON feature of ``opendata("eventi")`` as a :class:`DatedLandslide`."""
    props = feature.get("properties") or {}
    dated = parse_period(props.get("data_certa"), today)
    if not dated:
        return None
    start, end, clock = dated
    xy = _xy((feature.get("geometry") or {}).get("coordinates"))
    lon, lat = utm32n_to_lonlat(*xy) if xy else (None, None)
    accuracy = str(props.get("accuratezza_posizione") or "").strip().lower()
    main = props.get("evento_principale")
    return DatedLandslide(
        source="eventi",
        id=str(props.get("uid")),
        lon=lon,
        lat=lat,
        start=start,
        end=end,
        time=clock,
        precision="interval" if start != end else "hour" if clock else "day",
        interval_days=(end - start).days + 1,
        position_m=_EVENT_ACCURACY.get(accuracy),
        movement=_int(props.get("tipo_movimento")),
        region=_int(props.get("regione")),
        province=_int(props.get("provincia")),
        municipality=_int(props.get("comune")),
        main_event=None if main is None else str(main).upper() == "SI",
        citation=SOURCES["events"],
    )


def select(
    found: Iterable[DatedLandslide],
    *,
    since: date | None = None,
    until: date | None = None,
    region: int | None = None,
    max_interval_days: int | None = None,
    max_position_m: int | None = None,
) -> list[DatedLandslide]:
    """The landslides inside the dates (``since`` included, ``until`` excluded),
    the region (ISTAT code) and the precision asked for.

    ``max_position_m`` keeps only landslides whose source states an accuracy
    at least that good, so it leaves out every IFFI record.
    """
    return [
        d
        for d in found
        if (since is None or d.end >= since)
        and (until is None or d.start < until)
        and (region is None or d.region == region)
        and (max_interval_days is None or d.interval_days <= max_interval_days)
        and (
            max_position_m is None or (d.position_m is not None and d.position_m <= max_position_m)
        )
    ]


async def dated_landslides(
    idrogeo: IdroGEO,
    *,
    sources: Sequence[Source] = ("iffi", "eventi"),
    since: date | None = None,
    until: date | None = None,
    region: int | None = None,
    max_interval_days: int | None = None,
    max_position_m: int | None = None,
    directory: Path | None = None,
    drop_twins: bool = False,
) -> list[DatedLandslide]:
    """Every dated landslide of IFFI and of the events, with its precision, oldest first.

    IFFI is read from the API (one request, a few seconds); the events from
    the open-data file (100 kB, downloaded only if changed, into
    ``directory``). See :func:`select` for the filters. ``drop_twins`` leaves
    out the IFFI record of each pair of :func:`twins`, before the filters: the
    event stays, because it states how accurate its point is.
    """
    found: list[DatedLandslide] = []
    if "iffi" in sources:
        rows = idrogeo.iter_landslides(dict(_DATED), select=list(IFFI_FIELDS), page_size=100_000)
        found += [d async for r in rows if (d := from_iffi(r))]
    if "eventi" in sources:
        folder = await idrogeo.fetch(opendata("eventi", fmt="geojson"), directory)
        for path in sorted(folder.glob("*.json")):
            features = json.loads(path.read_text(encoding="utf-8")).get("features") or []
            found += [d for f in features if (d := from_event(f))]
    if drop_twins:
        same = {id(record) for record, _event in twins(found)}
        found = [d for d in found if id(d) not in same]
    chosen = select(
        found,
        since=since,
        until=until,
        region=region,
        max_interval_days=max_interval_days,
        max_position_m=max_position_m,
    )
    return sorted(chosen, key=lambda d: (d.start, d.source, d.id))


def distance_m(a: DatedLandslide, b: DatedLandslide) -> float | None:
    """Metres between two landslides, ``None`` when one has no point.

    On a plane tangent at their latitude: good to a few metres over the few
    kilometres :func:`twins` looks at, not for points far apart.
    """
    if a.lon is None or a.lat is None or b.lon is None or b.lat is None:
        return None
    return _metres(a.lon, a.lat, b.lon, b.lat)


def twins(
    found: Iterable[DatedLandslide], *, max_distance_m: float = 1000, max_days: int = 1
) -> list[tuple[DatedLandslide, DatedLandslide]]:
    """The pairs (IFFI record, event) that are probably the same landslide, nearest first.

    Both must be dated to the day or the hour, at most ``max_days`` apart, with
    points at most ``max_distance_m`` apart. A record and an event are in one
    pair at most: the nearest wins. A record dated by an interval is never
    paired: a year that contains the day of an event says too little.
    """
    if max_distance_m < 0 or max_days < 0:
        raise ValueError("max_distance_m and max_days must be 0 or more")
    by_day: dict[date, list[DatedLandslide]] = {}
    records = []
    for d in found:
        if d.interval_days != 1 or d.lon is None or d.lat is None:
            continue
        if d.source == "eventi":
            by_day.setdefault(d.start, []).append(d)
        else:
            records.append(d)
    close = []
    for record in records:
        for offset in range(-max_days, max_days + 1):
            for event in by_day.get(record.start + timedelta(days=offset), ()):
                apart = distance_m(record, event)
                if apart is not None and apart <= max_distance_m:
                    close.append((apart, record, event))
    taken: set[int] = set()
    pairs = []
    for _apart, record, event in sorted(close, key=lambda c: (c[0], c[1].id, c[2].id)):
        if id(record) not in taken and id(event) not in taken:
            taken |= {id(record), id(event)}
            pairs.append((record, event))
    return pairs


#: The time zone the sources write their days and times in.
ROME = ZoneInfo("Europe/Rome")


def instant_utc(landslide: DatedLandslide | Mapping[str, Any]) -> datetime:
    """The instant a dated landslide stands for, in UTC.

    The convention of every library of the family. With a ``time``, that time
    on the ``start`` day, read as Europe/Rome. Without one, the end of its
    day in Rome: midnight after ``end``, so an interval gives the end of its
    last day. Takes a :class:`DatedLandslide` or its plain record
    (:meth:`DatedLandslide.as_dict`): only ``start``, ``end`` and ``time``
    are read.

    ``2020-10-03`` at ``"14:30"`` is 12:30 UTC (summer time); ``2020-10-03``
    with no time is 22:00 UTC of that day, ``2020-12-27`` is 23:00 UTC.
    """
    record = landslide.as_dict() if isinstance(landslide, DatedLandslide) else landslide
    clock = record.get("time")
    if clock:
        hour, minute = (int(part) for part in str(clock).split(":")[:2])
        day = _day(record["start"])
        local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=ROME)
    else:
        day = _day(record["end"]) + timedelta(days=1)
        local = datetime(day.year, day.month, day.day, tzinfo=ROME)
    return local.astimezone(UTC)


#: The schema of :func:`as_record`, shared by the libraries of the family.
RECORD_SCHEMA = "opendata-record/v2"
#: Written in a record when its instant is the convention, not a time the source gives.
END_OF_DAY = "end of the day, Europe/Rome"
_CATALOGUES = {"iffi": "IdroGEO, IFFI", "eventi": "IdroGEO, eventi franosi"}


def as_record(landslide: DatedLandslide | Mapping[str, Any]) -> dict[str, Any]:
    """A dated landslide as an event record of the schema ``opendata-record/v2``.

    The shape an application reads from every library of the family: source
    and licence, the time with how wide it is, the place with how wide it is,
    and the codes as named values. Takes a :class:`DatedLandslide` or its
    plain record (:data:`RECORD_KEYS`); nothing is lost and nothing is added
    but the name of the region.

    ``time.instant`` is :func:`instant_utc`; ``time.convention`` is
    :data:`END_OF_DAY` when the source gives no time, ``time.local_time`` the
    time as written when it does. ``where`` is ``None`` without a point,
    ``where_accuracy_m`` ``None`` when the source does not state it (every
    IFFI record). ``reliability`` is ``None``: nobody scores one landslide;
    :func:`ispra_idrogeo.reliability.reliability` says how far to trust the
    inventory of its area.
    """
    from ispra_idrogeo import __version__

    row = landslide.as_dict() if isinstance(landslide, DatedLandslide) else landslide
    clock = row.get("time")
    when: dict[str, Any] = {
        "first": str(row["start"])[:10],
        "last": str(row["end"])[:10],
        "exact": True,
        "precision": row["precision"],
        "days": row["interval_days"],
        "instant": instant_utc(row).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if clock:
        when["local_time"] = str(clock)[:5]
    else:
        when["convention"] = END_OF_DAY
    lon, lat = row.get("lon"), row.get("lat")
    region: dict[str, Any] = {"value": row.get("region"), "scheme": "ISTAT region code"}
    if region["value"] in REGION_NAMES:
        region["label"] = REGION_NAMES[region["value"]]
    return {
        "schema": RECORD_SCHEMA,
        "kind": "event",
        "event": "landslide",
        "id": f"{row['source']}:{row['id']}",
        "source": {
            "name": _CATALOGUES[row["source"]],
            "url": f"{BASE_URL}/",
            "licence": "CC BY-SA 4.0",
            "attribution": row["citation"],
        },
        "made_by": {"name": "ispra-idrogeo", "version": __version__},
        "time": when,
        "where": None
        if lon is None or lat is None
        else {"type": "Point", "coordinates": [lon, lat]},
        "where_accuracy_m": row.get("position_m"),
        "reliability": None,
        "values": {
            "movement": {"value": row.get("movement"), "scheme": "IFFI movement type"},
            "region": region,
            "province": {"value": row.get("province"), "scheme": "ISTAT province code"},
            "municipality": {
                "value": row.get("municipality"),
                "scheme": "ISTAT municipality code",
            },
            "main_event": {"value": row.get("main_event"), "meaning": "the main event of a series"},
        },
    }


def twin_records(
    records: Iterable[Mapping[str, Any]], *, max_distance_m: float = 1000, max_days: int = 1
) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """The pairs of plain records, from two different sources, that are probably one landslide.

    The rule of :func:`twins` for any catalogue: both dated to the day
    (``interval_days`` of 1, or ``start`` equal to ``end`` when a record has
    no ``interval_days``), at most ``max_days`` apart, with points at
    most ``max_distance_m`` apart, and a different ``source``. Each record is
    in one pair at most: the nearest wins. Nearest pairs first; in a pair,
    the record that came first in ``records`` is first, so put the catalogue
    to drop (or to keep) first.

    Reads ``source``, ``lon``, ``lat``, ``start``, and ``interval_days`` or
    ``end`` (ISO days or dates); a record without a point or dated by an interval is never paired.
    It is a rule, not a fact: two landslides of one storm on one slope pair too.
    """
    if max_distance_m < 0 or max_days < 0:
        raise ValueError("max_distance_m and max_days must be 0 or more")
    by_day: dict[date, list[tuple[int, float, float, Mapping[str, Any]]]] = {}
    for position, record in enumerate(records):
        lon, lat = record.get("lon"), record.get("lat")
        if lon is None or lat is None:
            continue
        start = _day(record["start"])
        days = record.get("interval_days")
        if (days != 1) if days is not None else (start != _day(record.get("end", start))):
            continue
        by_day.setdefault(start, []).append((position, float(lon), float(lat), record))
    close = []
    for day, first in by_day.items():
        for offset in range(max_days + 1):
            for i, lon_a, lat_a, a in first:
                for j, lon_b, lat_b, b in by_day.get(day + timedelta(days=offset), ()):
                    if (offset == 0 and j <= i) or a.get("source") == b.get("source"):
                        continue
                    apart = _metres(lon_a, lat_a, lon_b, lat_b)
                    if apart <= max_distance_m:
                        close.append(
                            (apart, min(i, j), max(i, j), a if i < j else b, b if i < j else a)
                        )
    taken: set[int] = set()
    pairs = []
    for _apart, i, j, a, b in sorted(close, key=lambda c: c[:3]):
        if i not in taken and j not in taken:
            taken |= {i, j}
            pairs.append((a, b))
    return pairs


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _metres(lon_a: float, lat_a: float, lon_b: float, lat_b: float) -> float:
    east = (lon_a - lon_b) * 111_320.0 * math.cos(math.radians((lat_a + lat_b) / 2))
    return math.hypot(east, (lat_a - lat_b) * 110_574.0)


def summary(found: Iterable[DatedLandslide]) -> dict[str, Any]:
    """Counts: by source, by precision of the date and of the place, by year and region."""
    items = list(found)

    def count(key: Any) -> dict[str, int]:
        return {str(k): v for k, v in sorted(Counter(key(d) for d in items).items(), key=str)}

    return {
        "total": len(items),
        "by_source": count(lambda d: d.source),
        "by_precision": count(lambda d: d.precision),
        "by_position_m": count(lambda d: "not stated" if d.position_m is None else d.position_m),
        "by_year": count(lambda d: d.start.year),
        "by_region": count(lambda d: d.region),
    }


# UTM zone 32N (EPSG:32632) to longitude and latitude, WGS 84: the events file
# is in UTM, and a study crossing it with rainfall wants degrees. Krüger's
# series to n³ (as on the UTM page of Wikipedia); checked against PROJ in the
# tests to under a metre across Italy.
_A = 6378137.0
_F = 1 / 298.257223563
_K0 = 0.9996
_N = _F / (2 - _F)
_AA = _A / (1 + _N) * (1 + _N**2 / 4 + _N**4 / 64)
_BETA = (
    _N / 2 - 2 * _N**2 / 3 + 37 * _N**3 / 96,
    _N**2 / 48 + _N**3 / 15,
    17 * _N**3 / 480,
)
_DELTA = (
    2 * _N - 2 * _N**2 / 3 - 2 * _N**3,
    7 * _N**2 / 3 - 8 * _N**3 / 5,
    56 * _N**3 / 15,
)


def utm32n_to_lonlat(x: float, y: float) -> tuple[float, float]:
    """Longitude and latitude (degrees) of a point in EPSG:32632 (metres)."""
    xi = y / (_K0 * _AA)
    eta = (x - 500_000.0) / (_K0 * _AA)
    xi1 = xi - sum(
        b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(_BETA, 1)
    )
    eta1 = eta - sum(
        b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(_BETA, 1)
    )
    chi = math.asin(math.sin(xi1) / math.cosh(eta1))
    lat = chi + sum(d * math.sin(2 * j * chi) for j, d in enumerate(_DELTA, 1))
    lon = math.radians(9.0) + math.atan2(math.sinh(eta1), math.cos(xi1))
    return math.degrees(lon), math.degrees(lat)


def _xy(value: Any) -> tuple[float, float] | None:
    """The first two numbers of a coordinate list, or ``None``."""
    if (
        isinstance(value, list | tuple)
        and len(value) >= 2
        and all(isinstance(v, int | float) for v in value[:2])
    ):
        return float(value[0]), float(value[1])
    return None


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
