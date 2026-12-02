import asyncio
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from app import api
from app.data import (
    EXPOSURE,
    Cache,
    Data,
    UnavailableError,
    dated_features,
    panel,
    region_of,
)
from ispra_idrogeo import IdroGEO, IdrogeoError
from ispra_idrogeo.dated import from_iffi
from ispra_idrogeo.report import notes_it

PIR = {
    "nome": "Sarno",
    "extent": [[14.5, 40.7], [14.7, 40.9]],
    "ar_frp3p4p": 43.4,
    "aridp2_p": 6.0,
    "pop_res021": 30652,
    "ed_idr_p2": -1,
}
IFFI = {
    "nome": "Sarno",
    "frane_totali": 53,
    "eventi_totali": 2,
    "frane_monitorate": 1,
    "breadcrumb": [{"id": 4, "name": "Sud", "t": "m"}, {"id": 15, "name": "Campania", "t": "r"}],
    "frane_stats": [
        {"cod": 5, "nr_frane": 39},
        {"cod": 2, "nr_frane": 14},
        {"cod": 1, "nr_frane": 0},
    ],
}


def test_panel() -> None:
    found = panel(65135, PIR, IFFI, {"5": "Colamento rapido", "2": "Scivolamento"})
    assert found["name"] == "Sarno" and found["region"] == 15
    assert found["predisposition"]["landslide"]["label"] == "molto alta"
    assert found["predisposition"]["flood"]["label"] == "media"
    exposure = {e["key"]: e["value"] for e in found["exposure"]}
    assert exposure["pop_res021"] == 30652 and exposure["ed_idr_p2"] is None  # -1: not available
    assert [t["type"] for t in found["iffi"]["by_type"]] == ["Colamento rapido", "Scivolamento"]
    assert found["reliability"]["notes"][0].endswith("hanno una data al giorno.")
    assert "CC BY-SA 4.0" in found["citations"]["iffi"]
    none = panel(1, {}, {}, {})
    assert none["region"] is None and none["predisposition"]["flood"]["label"] == "non disponibile"
    assert none["reliability"] is None


def test_notes_in_italian() -> None:
    base = {
        "landslides": 1234,
        "day_share": 0.0004,
        "edited_since_2021_share": 0.5,
        "dated_since_2018": 0,
        "iffi_day_since_2018": 0,
        "events_since_2018": 0,
        "events_within_1km": 0,
    }
    notes = notes_it(base)
    assert notes[0] == "0 frane IFFI su 1.234 (meno dello 0,1%) hanno una data al giorno."
    assert notes[1] == "Record IFFI modificati dal 2021: 50,0%."
    assert "nessun dato può verificare" in notes[2]
    empty = notes_it(
        {
            **base,
            "landslides": 0,
            "dated_since_2018": 3,
            "events_since_2018": 3,
            "edited_since_2021_share": None,
        }
    )
    assert empty[0].startswith("In questo Comune IFFI non censisce") and empty[1].startswith(
        "Dal 2018"
    )
    assert region_of({"breadcrumb": [{"id": 9, "t": "p"}]}) is None


def test_dated_features_keep_the_municipality() -> None:
    here = from_iffi(
        {"id_frana": "1", "data_certa": "2019-11-12", "comune": 7, "point": [14.6, 40.8]}
    )
    elsewhere = from_iffi(
        {"id_frana": "2", "data_certa": "2019-11-12", "comune": 8, "point": [1, 2]}
    )
    nowhere = from_iffi({"id_frana": "3", "data_certa": "2019-11-12", "comune": 7})
    found = dated_features([d for d in (here, elsewhere, nowhere) if d], 7)
    assert [f["properties"]["id"] for f in found] == ["1"]
    assert found[0]["geometry"]["coordinates"] == [14.6, 40.8]


async def test_cache_keeps_answers_for_a_while() -> None:
    now = [0.0]
    calls = []

    async def make() -> int:
        calls.append(1)
        return len(calls)

    cache = Cache(10, clock=lambda: now[0])
    assert await cache.get("k", make) == 1 and await cache.get("k", make) == 1
    now[0] = 11
    assert await cache.get("k", make) == 2


def test_settings() -> None:
    found = api.settings(
        {"IDROGEO_COMUNE": "72006", "IDROGEO_ENTE": "Comune di Bari", "IDROGEO_APP_LOAD": "0"}
    )
    assert (found["comune"], found["ente"], found["load"]) == (72006, "Comune di Bari", False)
    assert api.settings({"IDROGEO_COMUNE": "x"})["comune"] == 65135
    assert "openstreetmap" in api.settings({"IDROGEO_TILES": ""})["tiles"]  # empty from compose


class FakeData(Data):
    def __init__(self) -> None:
        super().__init__(IdroGEO())
        self.state = {"warehouse": "loading", "layers": {}}

    async def find(self, text: str, limit: int = 10) -> list[dict[str, Any]]:
        return [{"code": 65135, "name": "Sarno"}]

    async def panel(self, code: int) -> dict[str, Any]:
        if code == 1:
            raise IdrogeoError("unknown")
        if code == 2:
            raise httpx.ReadTimeout("")
        return panel(code, PIR, IFFI, {})

    async def landslides(self, code: int) -> dict[str, Any]:
        raise UnavailableError("warehouse loading")

    async def dated(self, code: int) -> dict[str, Any]:
        if code == 2:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return {"type": "FeatureCollection", "features": []}

    async def contract(self) -> dict[str, Any]:
        return {"ok": True, "checks": [], "checked_at": "now"}


def test_routes() -> None:
    config = {**api.settings({}), "load": False}
    with TestClient(api.create_app(FakeData(), config)) as client:
        assert client.get("/api/health").json()["warehouse"]["warehouse"] == "loading"
        found = client.get("/api/config").json()
        assert found["comune"] == 65135 and "bollettino" in found["bulletin"]
        assert "non è un'allerta" not in found["note"] and "non usa la pioggia" in found["note"]
        assert "not an alert" in found["note_en"] and found["thresholds"][0] == [30.0, "very high"]
        assert client.get("/api/find?q=s").json() == []  # too short
        assert client.get("/api/find?q=sarno").json()[0]["code"] == 65135
        assert client.get("/api/comune/65135").json()["name"] == "Sarno"
        assert client.get("/api/comune/1").status_code == 502
        # IdroGEO not answering is a 502 too, never a 500 of this page
        down = client.get("/api/comune/2")
        assert down.status_code == 502
        assert down.json() == {"error": "IdroGEO non risponde", "detail": "ReadTimeout"}
        dropped = client.get("/api/comune/2/dated.geojson")
        assert dropped.status_code == 502 and "disconnected" in dropped.json()["detail"]
        assert client.get("/api/comune/65135/iffi.geojson").status_code == 503
        assert client.get("/api/comune/65135/dated.geojson").json()["features"] == []
        assert client.get("/api/contract").json()["ok"] is True
        csv = client.get("/api/comune/65135/dati.csv")
        assert csv.headers["content-type"].startswith("text/csv") and "non è un'allerta" in csv.text
        assert "comune-65135.csv" in csv.headers["content-disposition"]
        assert client.get("/api/comune/1/dati.csv").status_code == 502
        page = client.get("/")
        assert "<html" in page.text and page.headers["cache-control"] == "no-cache"
        assert client.get("/app.js").headers["cache-control"] == "no-cache"  # updates show at once


def _static(*paths: str) -> list[str]:
    config = {**api.settings({}), "load": False}
    with TestClient(api.create_app(FakeData(), config)) as client:
        return [client.get(path).text for path in paths]


def test_page_shell() -> None:
    page, css = _static("/", "/app.css")
    for marker in (
        'id="not-alert"',
        "Questa pagina non è un'allerta.",
        'id="why"',
        'id="panel-toggle"',
        'aria-controls="panel"',
        'id="summary"',
        'id="sections"',
        'id="how"',
        'id="credits"',
        'id="legend-box"',
        'id="exposure-kind"',
        'id="handle"',
    ):
        assert marker in page, marker
    assert 'id="legend"' not in page and "<footer" not in page
    # outside the panel: the warning stays when the panel closes
    assert page.index('id="not-alert"') < page.index('id="panel"')
    assert "420px" in css and "992px" in css


def test_page_sections() -> None:
    page, script = _static("/", "/app.js")
    # the four questions replace the tabs: plain <details>, no script needed to open them
    assert page.count('<details class="question"') == 4 and 'role="tab"' not in page
    for question in (
        "Quali frane sono censite?",
        "Quanto fidarsi di questi dati?",
        "Scarica dati e fonti",
        "Chiederlo a un assistente AI",
    ):
        assert question in page, question
    assert 'id="contract-dot"' in page
    assert (
        "ispra_idrogeo.facts" in page and "check_answer" in page
    )  # the AI section says how, and writes nothing
    # the key figures are built from the keys the API sends: a new one must reach the page
    for key, _label in EXPOSURE:
        assert key in script, key


def test_legend_is_always_on_the_map() -> None:
    (script,) = _static("/app.js")
    assert "function layerLabel(" in script and "function drawLegend(" in script
    assert "L.control.layers" not in script  # not hidden in a collapsed control
    for text in (
        "frana IFFI",
        "frana datata (ora/giorno)",
        "intervallo",
        "alone = precisione del punto",
    ):
        assert text in script, text  # the legend text is kept


async def test_layers_wait_for_the_warehouse() -> None:
    data = Data(IdroGEO())
    with pytest.raises(UnavailableError, match="not started"):
        await data.landslides(65135)
    await data.idrogeo.aclose()


async def test_the_dated_layer_does_not_hold_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import data as module

    arrived = asyncio.Event()
    calls: list[dict[str, Any]] = []
    here = from_iffi(
        {
            "id_frana": "1",
            "data_certa": "2019-11-12",
            "regione": 7,
            "comune": 7001,
            "point": [9.0, 44.4],
        }
    )
    other = from_iffi(  # another municipality
        {
            "id_frana": "2",
            "data_certa": "2019-11-12",
            "regione": 7,
            "comune": 7002,
            "point": [9.0, 44.4],
        }
    )

    async def slow(_idrogeo: IdroGEO, **options: Any) -> list[Any]:
        calls.append(options)
        await arrived.wait()
        if len(calls) == 1:
            raise httpx.ReadTimeout("")
        return [here, other]

    monkeypatch.setattr(module, "dated_landslides", slow)
    monkeypatch.setattr(module, "DATED_WAIT_S", 0.05)
    data = Data(IdroGEO())
    # IdroGEO is slow: the page hears "still loading", the reading goes on
    with pytest.raises(UnavailableError, match="ancora in arrivo"):
        await data.dated(7001)
    with pytest.raises(UnavailableError):
        await data.dated(7001)
    assert len(calls) == 1  # one reading for both requests
    assert calls[0] == {}  # the whole of Italy, shared by every region
    # it fails: the request that sees it says so, and the next one tries again
    arrived.set()
    with pytest.raises(httpx.ReadTimeout):
        await data.dated(7001)
    found = await data.dated(7001)
    assert len(calls) == 2
    assert [f["properties"]["id"] for f in found["features"]] == ["1"]  # its municipality only
    assert (await data.dated(7001))["features"] == found["features"] and len(calls) == 2  # kept
    await data.idrogeo.aclose()


async def test_the_warehouse_is_tried_again_until_it_loads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import data as module
    from ispra_idrogeo import warehouse

    seen: list[str] = []
    data = Data(IdroGEO())

    class Flaky:
        failures = 2

        def __init__(self, _path: object) -> None:
            pass

        def __enter__(self) -> "Flaky":
            return self

        def __exit__(self, *_: object) -> None:
            pass

        async def sync(self, _idrogeo: object, names: list[str]) -> None:
            seen.append(data.state["warehouse"])
            if Flaky.failures:
                Flaky.failures -= 1
                raise httpx.RemoteProtocolError("Server disconnected without sending a response.")

    waits: list[float] = []

    async def no_wait(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(warehouse, "Warehouse", Flaky)
    monkeypatch.setattr("app.data.asyncio.sleep", no_wait)
    monkeypatch.setattr(module, "RETRY_S", (30, 60))
    await data.load_warehouse(("frane_piff",))
    assert data.state == {"warehouse": "ready", "layers": {"frane_piff": "ready"}}
    assert waits == [30, 60]  # two failures, two waits, the second one longer
    assert seen == ["loading"] * 3
    Flaky.failures = 3
    waits.clear()
    await data.load_warehouse(("frane_piff",))
    assert waits == [30, 60, 60]  # the last wait repeats
    await data.idrogeo.aclose()


async def test_a_failure_says_when_the_next_try_is(monkeypatch: pytest.MonkeyPatch) -> None:
    from ispra_idrogeo import warehouse

    data = Data(IdroGEO())
    states: list[str] = []

    class Broken:
        def __init__(self, _path: object) -> None:
            raise OSError("disk full")

    async def stop(_seconds: float) -> None:
        states.append(data.state["warehouse"])
        raise asyncio.CancelledError

    monkeypatch.setattr(warehouse, "Warehouse", Broken)
    monkeypatch.setattr("app.data.asyncio.sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        await data.load_warehouse(("frane_piff",))
    assert states == ["failed: disk full (nuovo tentativo tra 30 s)"]
    await data.idrogeo.aclose()
