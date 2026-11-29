"""Answers from the data, shaped for an assistant: one call per question.

Each function reads IdroGEO (or the local warehouse) and returns a plain
``dict`` that carries ``source`` (citation and licence) and ``retrieved_at``
(UTC), with the codes decoded and long lists cut at ``limit`` rows, so an
assistant never receives 700,000 landslides at once. Whoever builds an
assistant or a tool server on this library can expose each function as one
tool, with :data:`ANSWER_RULES` as its instructions and
:data:`INDICATOR_GUIDE` as the glossary of the indicator keys.

Bad arguments raise :class:`ValueError`, refusals of IdroGEO
:class:`~ispra_idrogeo.errors.IdrogeoError`: both carry a message meant to be
read by the assistant.

    from ispra_idrogeo import IdroGEO, facts

    async with IdroGEO() as idrogeo:
        sarno = await facts.find_area(idrogeo, "Sarno")
        risk = await facts.area_risk(idrogeo, "comuni", sarno["results"][0]["code"])
"""

from __future__ import annotations

import asyncio
import difflib
import unicodedata
from collections.abc import AsyncIterator, Callable, MutableMapping
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from ispra_idrogeo.client import IdroGEO
from ispra_idrogeo.codes import Language, decode
from ispra_idrogeo.filters import event_filter, landslide_filter, site_filter
from ispra_idrogeo.grounding import SOURCES, Kind, check_claims, check_text, grounded
from ispra_idrogeo.outputs import (
    Area,
    Checked,
    Comparison,
    Grounded,
    HazardAt,
    Misquoted,
    Ranking,
    Reliability,
    Results,
)
from ispra_idrogeo.sources import (
    EVENT_LAYERS,
    LANDSLIDE_LAYERS,
    MOSAICS,
    PROVINCES,
    REGIONS,
    mosaic,
    opendata,
)

AreaLevel = Literal["regioni", "province", "comuni"]

#: The rules for whoever words answers from these functions.
#:
#: Meant for whoever builds an assistant or a tool server on this library:
#: give it to the model as its instructions, next to the functions of this
#: module exposed as tools under their own names.
ANSWER_RULES = """\
Italian landslide and flood data from ISPRA IdroGEO. Credit the source of
every number: the IFFI landslides and events and the hazard mosaics are
CC BY-SA 4.0 ("ISPRA \u2013 Regione <name>. Inventario dei Fenomeni Franosi in
Italia - IFFI. idrogeo.isprambiente.it"), the hazard and exposure
indicators CC BY 4.0 ("ISPRA — IdroGEO"). For a place or an address, use its
coordinates with hazard_at and landslides_near. Areas use ISTAT codes: call
find_area first to turn a name into a code. area_risk gives hazard and
exposure (residents, buildings, cultural heritage in each landslide class
P1-P4/AA and flood class P1-P3); area_landslides the IFFI inventory counts.
For questions over many points or areas, or your own SQL, use
warehouse_schema and warehouse_sql (a local copy made by `idrogeo sync`). To
rank or compare areas use rank_areas and compare_areas instead of doing
arithmetic yourself; INDICATOR_GUIDE explains every indicator key. Search
functions return at most `limit` rows; the totals are in area_landslides.
These are official hazard maps and inventories, not a safety assessment of a
site, and nothing here is an alert: for warnings, point to the Civil
Protection bulletins.

Every number in your answer must come from a result of these functions: do
not estimate, add up or extrapolate (rank_areas and compare_areas do the
arithmetic). null means not available, never zero. Each result carries
"source" (citation and licence) and "retrieved_at" (UTC): cite the source of
the numbers you use. For how far IFFI counts and dates can be trusted in a
place, use data_reliability.

Always call check_answer before you give an answer that has a number in it,
even a single number: pass your draft, the results you used and the
question. Fix every number it lists as unmatched or misquoted, then give the
answer. An answer with numbers that was not checked is not finished.
"""

#: What the indicator keys of :func:`area_risk` mean, for assistants and people.
INDICATOR_GUIDE = """\
# IdroGEO hazard and exposure indicators (area_risk, rank_areas)

Prefixes (what is counted):
- ar_     area, km² (ar_kmq: the whole area)
- pop_    residents (pop_res021: 2021 census, pop_res011: 2011)
- fam_    families
- ed_     buildings
- im_     businesses (local units)
- bbcc_   cultural heritage items (n_vir: all items in the area)
- pop_gio / pop_adu / pop_anz: young / adult / elderly residents

Hazard (where):
- _fr_    landslide hazard, PAI mosaic: p4 very high, p3 high, p2 medium,
          p1 moderate, aa attention areas; p3p4 = p3 + p4
- _idr_ or _id_  flood hazard: p3 high (frequent floods, 20-50 years),
          p2 medium (100-200 years), p1 low (rare, extreme events)

Shares: a key with _p (popfrp3p4p, popidp2_p, ar_frp4_p...) is a percentage
of the area's total, 0-100. Example: popfr_p3p4 = residents in landslide
hazard P3+P4; popfrp3p4p = the same as % of residents; pop_idr_p2 =
residents in flood hazard P2; popidp2_p = the same as %.

Source: ISPRA — IdroGEO, indicators CC BY 4.0.
"""

#: What :func:`compare_areas` shows when no indicator is asked for.
DEFAULT_INDICATORS = (
    "pop_res021",
    "popfr_p3p4",
    "popfrp3p4p",
    "pop_idr_p2",
    "popidp2_p",
    "ar_fr_p3p4",
    "ar_frp3p4p",
    "ar_id_p2",
    "aridp2_p",
)
#: Summaries of all areas of a level are kept on disk this long.
_FRESH = timedelta(days=30)
#: The heavy geometry fields a landslide record carries; the point stays.
_GEOMETRY = ("geom", "geom_polygon", "geom_linestring", "extent")
_CODED = (
    "tipo_movimento",
    "stato_attivita_1liv",
    "stato_attivita_2liv",
    "velocita_1ord",
    "movimento_1ord",
    "materiale_1ord",
    "cause",
    "metodo",
    "uso_suolo",
    "posizione_punto",
)
_SITE_CODES = ("stato_monitoraggio", "finalita_monitoraggio", "tipo_acquisizione", "strumentazione")


def fold(text: str) -> str:
    """Lower case, no accents, apostrophes and dashes as spaces: Forlì ~ forli."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    for mark in "'\u2019`-":
        plain = plain.replace(mark, " ")
    return " ".join(plain.split())


# Areas


async def find_area(
    idrogeo: IdroGEO,
    name: str,
    level: AreaLevel = "comuni",
    *,
    areas: MutableMapping[str, list[dict[str, Any]]] | None = None,
) -> Results:
    """ISTAT code of a region, province or municipality from (part of) its name.

    Accents, apostrophes and case are ignored; the exact name comes first, at
    most 20 rows. ``areas`` is an optional cache of the areas of each level,
    kept between calls (a ``dict`` will do). With no match the
    :class:`ValueError` names the closest areas.
    """
    known = areas if areas is not None else {}
    if level not in known:
        known[level] = await idrogeo.summary("iffi", level)
    wanted = fold(name)
    found = [a for a in known[level] if wanted in fold(str(a.get("nome", "")))]
    found.sort(key=lambda a: (fold(str(a["nome"])) != wanted, str(a["nome"])))
    if not found:
        names = {fold(str(a.get("nome", ""))): str(a.get("nome")) for a in known[level]}
        close = difflib.get_close_matches(wanted, names, n=5, cutoff=0.75)
        hint = f"; did you mean {', '.join(names[c] for c in close)}?" if close else ""
        raise ValueError(f"no {level} named like {name!r}{hint}")
    rows = [{"code": a["uid"], "name": a["nome"], "level": level} for a in found[:20]]
    return _answer(Results, rows, "idrogeo")


async def area_risk(
    idrogeo: IdroGEO, level: Literal["italia", AreaLevel], code: int | None = None
) -> Grounded:
    """Hazard and exposure indicators of Italy or one area (ISTAT code).

    Keys (see :data:`INDICATOR_GUIDE`): ar_* areas (km², *_p in %), pop_*
    residents, fam_* families, ed_* buildings, im_* businesses, bbcc_*
    cultural heritage; *_fr_* landslide hazard P1-P4/AA, *_idr_* flood
    hazard P1-P3.
    """
    return _answer(Grounded, await idrogeo.summary("pir", level, code), "indicators")


async def area_landslides(
    idrogeo: IdroGEO, level: Literal["italia", AreaLevel], code: int | None = None
) -> Area:
    """IFFI counts of Italy or one area: landslides by type (labelled), events, monitoring."""
    found = await idrogeo.summary("iffi", level, code)
    types = await idrogeo.labels("tipo_movimento")
    found["frane_stats"] = [
        {**s, "type": types.get(str(s.get("cod")))} for s in found.get("frane_stats") or []
    ]
    return _answer(Area, dict(found), "iffi")


async def rank_areas(
    idrogeo: IdroGEO,
    indicator: str,
    level: AreaLevel = "comuni",
    *,
    region: int | None = None,
    province: int | None = None,
    top: int = 10,
    lowest: bool = False,
    summary: Literal["pir", "iffi"] = "pir",
) -> Ranking:
    """The areas with the highest (or lowest) value of one indicator.

    ``indicator`` is a numeric key of :func:`area_risk` (summary ``"pir"``,
    e.g. popfrp3p4p, pop_idr_p2) or of :func:`area_landslides` (``"iffi"``,
    e.g. frane_totali); an unknown key raises :class:`ValueError` with the
    closest ones. ``region`` / ``province`` (ISTAT codes) keep only the areas
    inside them; ``top`` is 1 to 100. The first ranking of all 7,899
    municipalities asks IdroGEO once per municipality (a few minutes); the
    answers are kept on disk for 30 days, and a region's ranking is faster.
    """
    if not 1 <= top <= 100:
        raise ValueError("top must be between 1 and 100")
    rows = await idrogeo.summaries(summary, level, max_age=_FRESH, region=region, province=province)
    _check_indicators(rows, [indicator])
    valued = [r for r in rows if isinstance(r.get(indicator), int | float)]
    valued.sort(key=lambda r: r[indicator], reverse=not lowest)
    return _answer(
        Ranking,
        {
            "indicator": indicator,
            "order": "lowest first" if lowest else "highest first",
            "areas_compared": len(valued),
            "ranking": [
                {"rank": n, "code": r.get("uid"), "name": r.get("nome"), "value": r[indicator]}
                for n, r in enumerate(valued[:top], 1)
            ],
        },
        "indicators" if summary == "pir" else "iffi",
    )


async def compare_areas(
    idrogeo: IdroGEO,
    level: Literal["italia", "macroregioni", AreaLevel],
    codes: list[int],
    indicators: list[str] | None = None,
) -> Comparison:
    """Hazard and exposure indicators of 1 to 20 areas of one level, side by side.

    ``indicators`` are keys of :func:`area_risk`; by default
    :data:`DEFAULT_INDICATORS` (residents, area and their shares in landslide
    hazard P3+P4 and flood hazard P2), left empty where an area has none.
    """
    if not 1 <= len(codes) <= 20:
        raise ValueError("give between 1 and 20 codes")
    wanted = list(indicators or DEFAULT_INDICATORS)
    rows = await asyncio.gather(*(idrogeo.summary("pir", level, c) for c in codes))
    if indicators:
        _check_indicators(rows, wanted)
    return _answer(
        Comparison,
        {
            "indicators": wanted,
            "areas": [
                {"code": c, "name": r.get("nome"), **{k: r.get(k) for k in wanted}}
                for c, r in zip(codes, rows, strict=True)
            ],
        },
        "indicators",
    )


# Landslides, events, monitoring


async def landslide_record(idrogeo: IdroGEO, id_frana: str) -> Grounded:
    """The full record of one IFFI landslide, codes decoded, geometry left out."""
    record = await idrogeo.landslide(id_frana)
    labels = await idrogeo.code_labels([f for f in _CODED if f in record])
    decoded = {k: v for k, v in decode(record, labels).items() if k not in _GEOMETRY}
    return _answer(Grounded, decoded, "iffi")


async def search_landslides(
    idrogeo: IdroGEO,
    *,
    movement: int | None = None,
    activity: list[int] | None = None,
    region: int | None = None,
    province: int | None = None,
    municipality: int | None = None,
    modified_since: datetime | None = None,
    limit: int = 100,
) -> Results:
    """IFFI landslides by movement code, activity codes, area or change time.

    Activity: 100 active, 200 dormant, 300 stabilised, 400 relict. An area
    (ISTAT codes) reads the whole inventory first (~20 s); for an area's
    totals :func:`area_landslides` is instant. ``limit`` is 1 to 1000.
    """
    wanted = landslide_filter(movement=movement, activity=activity)
    if region or province or municipality:
        found = idrogeo.iter_landslides_in(
            region=region,
            province=province,
            municipality=municipality,
            filters=wanted,
            modified_since=modified_since,
        )
    else:
        found = idrogeo.iter_landslides(
            wanted, modified_since=modified_since, page_size=_page(limit)
        )
    return _answer(Results, await _take(found, _page(limit)), "iffi")


async def search_events(
    idrogeo: IdroGEO,
    *,
    region: int | None = None,
    province: int | None = None,
    municipality: int | None = None,
    movement: int | None = None,
    start: date | None = None,
    end: date | None = None,
    limit: int = 100,
) -> Results:
    """Dated landslide events by area (ISTAT codes), movement and dates.

    ``start`` is included, ``end`` excluded; ``limit`` is 1 to 1000.
    """
    found = idrogeo.iter_events(
        event_filter(
            region=region,
            province=province,
            municipality=municipality,
            movement=movement,
            start=start,
            end=end,
        ),
        page_size=_page(limit),
    )
    return _answer(Results, await _take(found, limit), "events")


async def monitoring_sites(
    idrogeo: IdroGEO,
    *,
    region: int | None = None,
    province: int | None = None,
    municipality: int | None = None,
    active: bool | None = None,
    limit: int = 100,
) -> Results:
    """Landslide monitoring sites by area (ISTAT codes) and whether active.

    With their instruments and the IFFI landslides they watch, codes decoded.
    """
    sites = await idrogeo.sites(
        site_filter(region=region, province=province, municipality=municipality, active=active)
    )
    labels = await idrogeo.code_labels(_SITE_CODES)
    return _answer(Results, [decode(s, labels) for s in sites[: _page(limit)]], "monitoring")


async def webcams(idrogeo: IdroGEO, region: int | None = None) -> Results:
    """Webcams pointed at landslides (geom in EPSG:3857 metres)."""
    return _answer(Results, await idrogeo.webcams(site_filter(region=region)), "monitoring")


async def code_list(idrogeo: IdroGEO, name: str, lang: Language = "en") -> Grounded:
    """One IdroGEO code list as {code: label}, e.g. tipo_movimento, cause."""
    return _answer(Grounded, await idrogeo.labels(name, lang), "idrogeo")


# A point


async def hazard_at(
    idrogeo: IdroGEO, lat: float, lon: float, *, lithology: bool = False
) -> HazardAt:
    """Landslide and flood hazard of a point (WGS 84), with municipality and slope.

    landslide: PAI class P4 very high, P3 high, P2 medium, P1 moderate, AA
    attention area, ``None`` outside. flood: the most frequent scenario
    reaching the point, P3 high probability, P2 medium, P1 low.
    ``lithology=True`` adds the rock type but takes ~16 s longer.
    """
    found = await idrogeo.hazard_at(lat, lon, lithology=lithology)
    return _answer(HazardAt, asdict(found), "hazard")


async def landslides_near(
    idrogeo: IdroGEO, lat: float, lon: float, radius_m: float = 500, limit: int = 50
) -> Results:
    """IFFI landslides within ``radius_m`` (at most 5,000) of a point, nearest first.

    Each with ``distance_m`` (0 when the point is on the landslide) and the
    type of movement; ``limit`` is 1 to 1000.
    """
    found = await idrogeo.landslides_near(lat, lon, radius_m, limit=1000)
    return _answer(Results, found[: _page(limit)], "iffi")


# The local warehouse


async def warehouse_schema(warehouse: Path | None = None) -> Grounded:
    """The layers and tables of the local warehouse (``idrogeo sync``) and their columns.

    ``warehouse`` is the DuckDB file (default: in the download folder), opened
    read-only. Needs the ``warehouse`` extra. Without a warehouse the error
    says to run ``idrogeo sync frane_piff pai_frane idraulica`` once.
    """
    schema = await _local(warehouse, lambda w: {"layers": w.layers(), "tables": w.schema()})
    return _answer(Grounded, schema, "warehouse")


async def warehouse_sql(sql: str, limit: int = 200, *, warehouse: Path | None = None) -> Results:
    """One read-only DuckDB SELECT on the local warehouse, at most ``limit`` rows.

    For many points or areas at once, joins and spatial predicates. Tables
    are in EPSG:32632 metres (geom column, returned as WKT); DuckDB spatial
    functions work (ST_Intersects, ST_DWithin, ST_Area). pai_frane and
    idraulica carry ``class`` (P4…P1/AA, P3…P1) and are CC BY-SA 4.0.
    Anything but one SELECT raises :class:`ValueError`.
    """
    rows = await _local(warehouse, lambda w: w.query(sql, limit=limit))
    return _answer(Results, rows, "warehouse")


# About the data


async def data_freshness(idrogeo: IdroGEO) -> Results:
    """When ISPRA last changed each published file: date, age in days and size.

    The IFFI layers, events and hazard mosaics, from one HEAD request each.
    """
    from ispra_idrogeo.freshness import freshness

    return _answer(Results, [f.as_dict() for f in await freshness(idrogeo)], "idrogeo")


def data_reliability(level: AreaLevel, code: int) -> Reliability:
    """How far the IFFI inventory and the dated events can be trusted in one area.

    Shares of landslides with a date and with a date to the day, landslides
    dated since 2018, how recently the records were edited, and what is not
    measured; from a table shipped with the library (no network).
    """
    from ispra_idrogeo.reliability import reliability

    return _answer(Reliability, reliability(level, code).as_dict(), "iffi")


def check_answer(text: str, facts: Any, question: str = "") -> Checked:
    """The numbers of a draft answer that the facts do not back.

    ``unmatched``: numbers and dates of ``text`` that match no figure of
    ``facts`` (the results the draft was written from; numbers in
    ``question`` are allowed), see :func:`~ispra_idrogeo.grounding.check_text`.
    ``misquoted``: numbers said of a known indicator that do not match it,
    see :func:`~ispra_idrogeo.grounding.check_claims`. ``ok`` when both are
    empty.
    """
    missing = check_text(text, facts, question)
    wrong = [cast(Misquoted, asdict(m)) for m in check_claims(text, facts)]
    return {"unmatched": missing, "misquoted": wrong, "ok": not missing and not wrong}


def dataset_catalogue() -> dict[str, Any]:
    """The layers, mosaics and area names :func:`download_dataset` accepts, with licences."""
    return {
        "landslide_layers": list(LANDSLIDE_LAYERS),
        "event_layers": list(EVENT_LAYERS),
        "mosaics": list(MOSAICS),
        "areas": ["ispra", *sorted(REGIONS.values()), *sorted(PROVINCES.values())],
        "crs": "EPSG:32632",
        "licences": {
            "landslide_layers": SOURCES["iffi"],
            "event_layers": SOURCES["events"],
            "mosaics": "CC BY-SA 4.0 (citation in each ZIP's licence PDF)",
        },
    }


async def download_dataset(
    idrogeo: IdroGEO, dataset: str, area: str = "ispra", *, geojson: bool = False
) -> Path:
    """Download (only if changed) and unpack an open-data layer; its local path.

    Datasets: the IFFI layers (frane_piff, frane_poly, frane_line, aree_poly,
    dgpv_poly), eventi, segnalazioni, or the mosaics pai_frane and idraulica
    (``area`` is ignored for them). ``area``: ``"ispra"`` (Italy) or a region
    or province file name. The file goes in the client's download folder.
    """
    if dataset in MOSAICS:
        found = mosaic(dataset)
    elif dataset in (*LANDSLIDE_LAYERS, *EVENT_LAYERS):
        found = opendata(dataset, area, "geojson" if geojson else "shapefile")
    else:
        raise ValueError(f"unknown dataset {dataset!r}")
    return await idrogeo.fetch(found)


# Ready questions


def area_profile_prompt(place: str, level: AreaLevel = "comuni") -> str:
    """A request for a plain-language risk profile of one region, province or town."""
    return (
        f"Write a short, plain-language risk profile of {place} ({level}) from "
        "ISPRA IdroGEO data. Use find_area to get its ISTAT code, then "
        "area_risk, area_landslides and monitoring_sites. Put it in context "
        "with area_risk of its province or region (find_area with that level). "
        "Report residents, buildings "
        "and cultural heritage in landslide hazard P3+P4 and flood hazard P2, "
        "the landslides by type, and who monitors them. Quote only numbers the "
        'data returned, credit "Source: ISPRA — IdroGEO (indicators CC BY 4.0, '
        'IFFI CC BY-SA 4.0)", and say '
        "that this is not a safety assessment of any site."
    )


def recent_events_prompt(place: str, since: str) -> str:
    """A request for the dated landslide events of a place since a date (YYYY-MM-DD)."""
    return (
        f"List the landslide events recorded by ISPRA IdroGEO in {place} since "
        f"{since}. Use find_area for the ISTAT code (region, province or "
        "municipality), then search_events with start set to that date. Group "
        "them by month and type of movement, give the total, and credit "
        '"Source: ISPRA \u2013 IFFI, idrogeo.isprambiente.it (CC BY-SA 4.0)".'
    )


# Helpers


def _check_indicators(rows: list[dict[str, Any]], keys: list[str]) -> None:
    """A readable error, with the closest keys, for an indicator no row has."""
    known = {k for r in rows for k, v in r.items() if isinstance(v, int | float)}
    if not known:
        raise ValueError("no area found")
    for key in keys:
        if key not in known:
            close = difflib.get_close_matches(key, known, n=5, cutoff=0.6)
            hint = f"; close: {', '.join(close)}" if close else ""
            raise ValueError(f"unknown indicator {key!r}{hint} (see INDICATOR_GUIDE)")


def _page(limit: int) -> int:
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    return limit


def _answer[S](_shape: type[S], answer: Any, kind: Kind) -> S:
    """``grounded`` as the declared shape (a TypedDict: no check at run time)."""
    return cast(S, grounded(answer, kind))


async def _take(rows: AsyncIterator[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    out = []
    async for row in rows:
        out.append(row)
        if len(out) == limit:
            break
    return out


async def _local[T](path: Path | None, call: Callable[[Any], T]) -> T:
    """``call(warehouse)`` on a read-only warehouse, off the event loop."""

    def run() -> T:
        from ispra_idrogeo.warehouse import Warehouse

        with Warehouse(path, read_only=True) as opened:
            return call(opened)

    return await asyncio.to_thread(run)
