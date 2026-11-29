"""What the page shows, read through the library: no rain, no alert.

:class:`Data` answers the page's questions about one municipality: the
panel (predisposition classes, exposure, IFFI, how far to trust, sources),
the layers as GeoJSON (PAI 2024 polygons and IFFI points from the local
warehouse, dated landslides from the library), the state of the contract
with IdroGEO, and downloads. Answers are kept in memory for a while, so a
page opened by many people asks IdroGEO once.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ispra_idrogeo import LANDSLIDE_FIELDS, IdroGEO, mosaic
from ispra_idrogeo.dated import DatedLandslide, dated_landslides
from ispra_idrogeo.grounding import SOURCES
from ispra_idrogeo.predisposition import ITALIAN, predisposition
from ispra_idrogeo.reliability import reliability
from ispra_idrogeo.report import (  # shared with idrogeo report, so the two say the same
    MEASURES_IT,
    NOT_MEASURED_IT,
    NOTE_IT,
    RULE_IT,
    notes_it,
)

#: The layers the page loads into its warehouse at start.
LAYERS = ("frane_piff", "pai_frane_2024")
#: Exposure figures shown in the panel: (key, label).
EXPOSURE = (
    ("pop_res021", "Residenti (censimento 2021)"),
    ("popfr_p3p4", "Residenti in pericolo frana P3+P4"),
    ("popfrp3p4p", "… in % dei residenti"),
    ("pop_idr_p2", "Residenti in pericolo alluvione P2"),
    ("popidp2_p", "… in % dei residenti"),
    ("ed_fr_p3p4", "Edifici in pericolo frana P3+P4"),
    ("ed_idr_p2", "Edifici in pericolo alluvione P2"),
    ("bbccfrp3p4", "Beni culturali in pericolo frana P3+P4"),
    ("bbcc_id_p2", "Beni culturali in pericolo alluvione P2"),
)
CITATIONS = {
    "pai_2024": (
        "ISPRA - Mosaicatura nazionale delle aree a pericolosità da frana PAI (v. 5.0 - 2024) - "
        "Piattaforma IdroGEO https://idrogeo.isprambiente.it, CC BY 4.0"
    ),
    "flood": (
        "ISPRA — servizio mappe di IdroGEO: mosaicature PAI di pericolo frana e alluvione, "
        "https://idrogeo.isprambiente.it (alluvioni v. 5.0 2020, CC BY-SA 4.0; il servizio non "
        "dice quale edizione mostra)"
    ),
    "iffi": SOURCES["iffi"],
    "events": SOURCES["events"],
    "indicators": SOURCES["indicators"],
    "boundaries": "ISTAT, confini comunali 2019, dal servizio WMS di IdroGEO",
}
SARNO = (40.829, 14.617)
#: How long a request waits for the dated landslides before the page says they are
#: still loading. Reading them all from IdroGEO takes seconds on a good day and
#: minutes on a bad one; the reading goes on, and the next request gets it.
DATED_WAIT_S = 20.0
#: Seconds to wait before loading the warehouse again after a failure: IdroGEO
#: drops a connection now and then, and a page should not stay without its
#: layers until someone restarts it. The last wait repeats.
RETRY_S: tuple[float, ...] = (30, 60, 120, 300, 600)


class Cache:
    """Answers kept for ``ttl`` seconds, one computation at a time per key."""

    def __init__(self, ttl: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl, self._clock = ttl, clock
        self._kept: dict[Any, tuple[float, Any]] = {}
        self._locks: dict[Any, asyncio.Lock] = {}

    async def get(self, key: Any, make: Callable[[], Awaitable[Any]]) -> Any:
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            kept = self._kept.get(key)
            if kept and self._clock() - kept[0] < self.ttl:
                return kept[1]
            value = await make()
            self._kept[key] = (self._clock(), value)
            return value


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def region_of(summary: dict[str, Any]) -> int | None:
    """The ISTAT region code from a summary's breadcrumb."""
    for crumb in summary.get("breadcrumb") or []:
        if crumb.get("t") == "r":
            return int(crumb["id"])
    return None


def panel(
    code: int, pir: dict[str, Any], iffi: dict[str, Any], types: dict[str, str]
) -> dict[str, Any]:
    """Everything the side panel shows for one municipality."""
    classes = predisposition(pir)
    return {
        "code": code,
        "name": pir.get("nome") or iffi.get("nome"),
        "extent": pir.get("extent") or iffi.get("extent"),
        "region": region_of(iffi) or region_of(pir),
        "breadcrumb": [c.get("name") for c in iffi.get("breadcrumb") or []],
        "predisposition": {
            kind: {
                **c.as_dict(),
                "label": ITALIAN[c.step] if c.step else "non disponibile",
                "measures": MEASURES_IT[kind],
                "rule": RULE_IT,
                "note": NOTE_IT,
            }
            for kind, c in classes.items()
        },
        "exposure": [
            {"key": key, "label": label, "value": _value(pir.get(key))} for key, label in EXPOSURE
        ],
        "iffi": {
            "landslides": iffi.get("frane_totali"),
            "by_type": sorted(
                (
                    {
                        "type": types.get(str(s.get("cod")), str(s.get("cod"))),
                        "n": s.get("nr_frane"),
                    }
                    for s in iffi.get("frane_stats") or []
                    if s.get("nr_frane")
                ),
                key=lambda t: -int(t["n"]),
            ),
            "events": iffi.get("eventi_totali"),
            "monitored": iffi.get("frane_monitorate"),
            "monitoring_sites": iffi.get("siti_monitoraggio_totali"),
        },
        "reliability": _reliability_it(code),
        "citations": CITATIONS,
        "retrieved_at": _now(),
    }


def _value(value: Any) -> Any:
    """``None`` for IdroGEO's "not available" (-1)."""
    return None if isinstance(value, int | float) and value < 0 else value


def _reliability_it(code: int) -> dict[str, Any] | None:
    try:
        found = reliability("comuni", code).as_dict()
    except ValueError:  # a municipality the shipped table does not know
        return None
    return {**found, "notes": notes_it(found), "not_measured": list(NOT_MEASURED_IT)}


def feature(geometry: dict[str, Any], properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def dated_features(found: list[DatedLandslide], code: int) -> list[dict[str, Any]]:
    """The dated landslides of one municipality as GeoJSON features."""
    return [
        feature(
            {"type": "Point", "coordinates": [d.lon, d.lat]},
            {**d.as_dict(), "layer": "dated", "citation": d.citation},
        )
        for d in found
        if d.municipality == code and d.lon is not None and d.lat is not None
    ]


class UnavailableError(Exception):
    """A layer that is not ready (the warehouse is still loading, or failed)."""


class Data:
    """The page's questions, answered with the library and kept in memory."""

    def __init__(self, idrogeo: IdroGEO, warehouse: Path | None = None) -> None:
        self.idrogeo = idrogeo
        self.warehouse = warehouse
        self.state: dict[str, Any] = {"warehouse": "not started", "layers": {}}
        self._day = Cache(24 * 3600)
        self._hour = Cache(3600)
        self._reader: Any = None
        self._dated: asyncio.Task[list[DatedLandslide]] | None = None
        self._reading = threading.Lock()  # one DuckDB connection, one query at a time

    # the warehouse, loaded once in the background

    async def load_warehouse(self, layers: tuple[str, ...] = LAYERS) -> None:
        """Download (if changed) and load the layers; the page shows the state.

        A failure is shown on the page and tried again after :data:`RETRY_S`
        (30 seconds, then longer, then every 10 minutes) until it works. A
        layer already loaded is not downloaded again: ``sync`` asks only for
        what changed.
        """
        attempt = 0
        while not await self._load_once(layers):
            wait = RETRY_S[min(attempt, len(RETRY_S) - 1)]
            self.state["warehouse"] += f" (nuovo tentativo tra {wait:g} s)"
            attempt += 1
            await asyncio.sleep(wait)

    async def _load_once(self, layers: tuple[str, ...]) -> bool:
        from ispra_idrogeo.warehouse import Warehouse

        self.state["warehouse"] = "loading"
        try:
            with Warehouse(self.warehouse) as opened:
                for name in layers:
                    self.state["layers"][name] = "loading"
                    await opened.sync(self.idrogeo, [name])
                    self.state["layers"][name] = "ready"
        except Exception as exc:  # shown on the page, never fatal
            self.state["warehouse"] = f"failed: {exc or type(exc).__name__}"
            return False
        self.state["warehouse"] = "ready"
        return True

    def _query(self, sql: str, params: list[Any]) -> list[dict[str, Any]]:
        from ispra_idrogeo.warehouse import Warehouse

        if self.state["warehouse"] != "ready":
            raise UnavailableError(f"warehouse {self.state['warehouse']}")
        with self._reading:
            if self._reader is None:
                self._reader = Warehouse(self.warehouse, read_only=True)
            rows: list[dict[str, Any]] = self._reader.query(sql, params, limit=10_000)
            return rows

    # the page's questions

    async def municipalities(self) -> list[dict[str, Any]]:
        async def make() -> list[dict[str, Any]]:
            rows = await self.idrogeo.summary("iffi", "comuni")
            return [{"code": int(r["uid"]), "name": str(r["nome"])} for r in rows]

        found: list[dict[str, Any]] = await self._day.get("municipalities", make)
        return found

    async def find(self, text: str, limit: int = 10) -> list[dict[str, Any]]:
        from ispra_idrogeo.facts import fold as _fold

        wanted = _fold(text)
        found = [m for m in await self.municipalities() if wanted in _fold(m["name"])]
        found.sort(
            key=lambda m: (
                _fold(m["name"]) != wanted,
                not _fold(m["name"]).startswith(wanted),
                m["name"],
            )
        )
        return found[:limit]

    async def panel(self, code: int) -> dict[str, Any]:
        async def make() -> dict[str, Any]:
            pir, iffi, types = await asyncio.gather(
                self.idrogeo.summary("pir", "comuni", code),
                self.idrogeo.summary("iffi", "comuni", code),
                self.idrogeo.labels("tipo_movimento", "it"),
            )
            return panel(code, pir, iffi, types)

        found: dict[str, Any] = await self._day.get(("panel", code), make)
        return found

    async def landslides(self, code: int) -> dict[str, Any]:
        """The IFFI points of a municipality, from the warehouse."""
        rows = await asyncio.to_thread(
            self._query,
            "SELECT id_frana, nome_tipo, ST_AsGeoJSON(ST_Transform(geom, 'EPSG:32632', "
            "'EPSG:4326')) AS shape FROM frane_piff WHERE comune = ?",
            [code],
        )
        features = [
            feature(
                json.loads(r["shape"]),
                {
                    "id_frana": r["id_frana"],
                    "type": r["nome_tipo"],
                    "layer": "iffi",
                    "citation": CITATIONS["iffi"],
                },
            )
            for r in rows
        ]
        return {"type": "FeatureCollection", "features": features, "truncated": len(rows) >= 10_000}

    async def hazard(self, code: int) -> dict[str, Any]:
        """The PAI 2024 polygons crossing the municipality's box, simplified to 5 m."""
        extent = (await self.panel(code))["extent"]
        if not extent:
            raise UnavailableError("no extent for this municipality")
        (west, south), (east, north) = extent
        rows = await asyncio.to_thread(
            self._query,
            "WITH box AS (SELECT ST_Transform(ST_MakeEnvelope(?, ?, ?, ?), 'EPSG:4326', "
            "'EPSG:32632') AS b) SELECT class, ST_AsGeoJSON(ST_Transform(ST_Simplify(geom, 5), "
            "'EPSG:32632', 'EPSG:4326')) AS shape FROM pai_frane_2024, box "
            "WHERE ST_Intersects(geom, b)",
            [west, south, east, north],
        )
        features = [
            feature(
                json.loads(r["shape"]),
                {
                    "class": r["class"],
                    "layer": "pai_2024",
                    "citation": CITATIONS["pai_2024"],
                },
            )
            for r in rows
        ]
        return {"type": "FeatureCollection", "features": features, "truncated": len(rows) >= 10_000}

    async def dated(self, code: int) -> dict[str, Any]:
        """The dated landslides of a municipality, with their precision.

        All of Italy is read once an hour, in one reading shared by every
        request and every region. A request waits at most :data:`DATED_WAIT_S`
        seconds: past that it raises :class:`UnavailableError` (the page says
        "still loading") and the reading goes on for the next one. A reading
        that failed is tried again by the next request. Nothing else is asked
        of IdroGEO first: the landslides carry their municipality.
        """

        async def make() -> list[DatedLandslide]:
            return await dated_landslides(self.idrogeo)

        if self._dated is None or self._dated.done():
            self._dated = asyncio.create_task(self._hour.get("dated", make))
        try:
            found = await asyncio.wait_for(asyncio.shield(self._dated), DATED_WAIT_S)
        except TimeoutError:
            raise UnavailableError(
                "le frane datate sono ancora in arrivo da IdroGEO: riprova tra poco"
            ) from None
        return {"type": "FeatureCollection", "features": dated_features(found, code)}

    async def contract(self) -> dict[str, Any]:
        """A live check that the calls the page and Limen use still work (the lesson of #9)."""

        async def check(name: str, run: Callable[[], Awaitable[bool]]) -> dict[str, Any]:
            try:
                ok = await run()
                return {"name": name, "ok": ok, "detail": "" if ok else "risposta inattesa"}
            except Exception as exc:  # any failure is the answer
                return {"name": name, "ok": False, "detail": f"{type(exc).__name__}: {exc}"[:200]}

        async def search() -> bool:
            rows = await self.idrogeo.search_landslides(limit=1)
            return bool(rows) and set(LANDSLIDE_FIELDS) <= rows[0].keys()

        async def summary() -> bool:
            return int((await self.idrogeo.summary("iffi", "italia"))["frane_totali"]) > 700_000

        async def point() -> bool:
            return (await self.idrogeo.hazard_at(*SARNO)).landslide == "P4"

        async def files() -> bool:
            return (await self.idrogeo.head(mosaic("pai_frane_2024"))).size is not None

        async def make() -> dict[str, Any]:
            checks = await asyncio.gather(
                check("Ricerca delle frane (campi espliciti, #9)", search),
                check("Conteggi IFFI dell'Italia", summary),
                check("Pericolo in un punto (WMS): Sarno è P4", point),
                check("File della mappa PAI 2024", files),
            )
            return {"checked_at": _now(), "ok": all(c["ok"] for c in checks), "checks": checks}

        found: dict[str, Any] = await self._hour.get("contract", make)
        return found

    async def csv_of(self, code: int) -> str:
        """The panel's figures as CSV, with sources and licences."""
        found = await self.panel(code)
        out = io.StringIO()
        write = csv.writer(out)
        write.writerow(["voce", "valore", "fonte"])
        for kind, c in found["predisposition"].items():
            write.writerow(
                [f"predisposizione {kind} (non è un'allerta)", c["label"], c["measures"]]
            )
        for item in found["exposure"]:
            write.writerow([item["label"], item["value"], CITATIONS["indicators"]])
        write.writerow(["Frane IFFI", found["iffi"]["landslides"], CITATIONS["iffi"]])
        for item in found["iffi"]["by_type"]:
            write.writerow([f"Frane IFFI: {item['type']}", item["n"], CITATIONS["iffi"]])
        for note in found["reliability"]["notes"]:
            write.writerow(
                ["Quanto fidarsi", note, f"reliability {found['reliability']['built_on']}"]
            )
        write.writerow(["Letto il", found["retrieved_at"], "https://idrogeo.isprambiente.it"])
        return out.getvalue()
