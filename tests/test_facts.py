from __future__ import annotations

import io
import json
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from ispra_idrogeo import IdroGEO, IdrogeoError, facts


def _zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("eventi_opendata.shp", b"SHP")
    return buffer.getvalue()


_ZIP = _zip()


async def _sleep(_s: float) -> None:
    return None


def _labels(name: str) -> list[dict[str, str]]:
    words = {
        "tipo_movimento": ("5", "rapid debris flow"),
        "strumento_monitoraggio": ("15", "inclinometer"),
    }
    code, label = words.get(name, ("1", f"{name} 1"))
    return [{"codice": code, "descrizione_en": label}]


_COMUNI = (
    (72006, "Bari", 16),
    (72004, "Altamura", 16),
    (1001, "Sbari", 1),
    (40012, "Forlì", 8),
    (62070, "Sant'Agata de' Goti", 15),
)


def _api(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/geoserver/wms":
        if "buffer" in request.url.params:
            points = [[14.63, 40.838], [14.6301, 40.838]]
            features = [
                {
                    "id": f"frane_piff_opendata.{n}",
                    "geometry": {"type": "Point", "coordinates": p},
                    "properties": {"id_frana": str(n)},
                }
                for n, p in enumerate(points)
            ]
            return httpx.Response(200, json={"features": features})
        return httpx.Response(200, json={"features": [{"properties": {"cod_per_it": 3}}]})
    if path.startswith("/opendata/"):
        return httpx.Response(200, content=_ZIP)
    path = path.removeprefix("/api/")
    body = json.loads(request.content) if request.content else None
    rows: Any
    if path in ("iffi/comuni", "pir/comuni"):
        rows = [
            {"uid": c, "pro_com": c, "nome": n, "cod_reg": r, "cod_prov": c // 1000}
            for c, n, r in _COMUNI
        ]
    elif path.startswith("pir/comuni/"):
        code = int(path.removeprefix("pir/comuni/"))
        name = next(n for c, n, _ in _COMUNI if c == code)
        rows = {"uid": code, "nome": name, "popfrp3p4p": code / 1000, "pop_res021": 10}
        if code == 1001:
            rows["popfrp3p4p"] = None  # not every area has every value
    elif path == "iffi/comuni/72006":
        rows = {"nome": "Bari", "frane_stats": [{"cod": 5, "nr_frane": 3}], "frane_totali": 3}
    elif path == "pir/italia":
        rows = {"nome": "Italia", "pop_idr_p2": 6818375}
    elif path.startswith("dizionari/"):
        rows = _labels(path.removeprefix("dizionari/"))
    elif path == "frana/0017680500":
        rows = {"id_frana": "0017680500", "tipo_movimento": 5, "geom_polygon": {}, "point": [1, 2]}
    elif path == "frana/0000000000":
        return httpx.Response(401, json={"message": "Missing authorization header"})
    elif path in ("frana/searchfilter", "evento/main/filter"):
        limit = int(request.url.params["limit"])
        rows = [
            {"n": n, "body": body, "regione": 15 if n % 2 else 14} for n in range(min(limit, 250))
        ]
    elif path == "sito/filter":
        rows = [{"uid": f"SI{n}", "strumentazione": [15], "body": body} for n in range(3)]
    elif path == "webcam/filter":
        rows = [{"id_sensore": "SW00000001", "body": body}]
    else:
        raise AssertionError(path)
    return httpx.Response(200, json=rows)


def _client() -> IdroGEO:
    return IdroGEO(httpx.AsyncClient(transport=httpx.MockTransport(_api)), sleep=_sleep)


def _bare(answer: Any) -> Any:
    """The answer without its source and time, checked to be there."""
    assert answer["source"] and answer["retrieved_at"].endswith("Z"), answer
    if "results" in answer:
        return answer["results"]
    return {k: v for k, v in answer.items() if k not in ("source", "retrieved_at")}


def test_the_rules_name_the_functions() -> None:
    import ispra_idrogeo

    assert ispra_idrogeo.ANSWER_RULES is facts.ANSWER_RULES
    for name in ("find_area", "rank_areas", "check_answer", "data_reliability", "INDICATOR_GUIDE"):
        assert name in facts.ANSWER_RULES
        assert hasattr(facts, name), name
    assert "popfrp3p4p" in facts.INDICATOR_GUIDE


async def test_areas_and_risk() -> None:
    idrogeo = _client()
    found = _bare(await facts.find_area(idrogeo, "BARI"))
    assert found[0] == {"code": 72006, "name": "Bari", "level": "comuni"}  # exact name first
    assert [a["name"] for a in found] == ["Bari", "Sbari"]
    assert _bare(await facts.area_risk(idrogeo, "italia"))["pop_idr_p2"] == 6818375
    counts = _bare(await facts.area_landslides(idrogeo, "comuni", 72006))
    assert counts["frane_stats"] == [{"cod": 5, "nr_frane": 3, "type": "rapid debris flow"}]


async def test_the_areas_can_be_kept_between_calls() -> None:
    idrogeo = _client()
    areas: dict[str, list[dict[str, Any]]] = {}
    await facts.find_area(idrogeo, "Bari", areas=areas)
    assert next(a["nome"] for a in areas["comuni"]) == "Bari"
    areas["comuni"] = [{"uid": 1, "nome": "Kept"}]
    assert _bare(await facts.find_area(idrogeo, "kept", areas=areas))[0]["code"] == 1


async def test_landslides_events_sites() -> None:
    idrogeo = _client()
    record = _bare(await facts.landslide_record(idrogeo, "0017680500"))
    assert record["tipo_movimento_label"] == "rapid debris flow"
    assert "geom_polygon" not in record and record["point"] == [1, 2]
    found = _bare(await facts.search_landslides(idrogeo, movement=6, activity=[100], limit=5))
    assert len(found) == 5 and found[0]["body"] == {
        "tipo_movimento": 6,
        "stato_attivita_1liv": "eq.100",
    }
    campania = _bare(await facts.search_landslides(idrogeo, region=15, movement=5, limit=3))
    assert [r["n"] for r in campania] == [1, 3, 5] and campania[0]["body"] == {"tipo_movimento": 5}
    events = _bare(
        await facts.search_events(idrogeo, region=16, start=date(2023, 1, 1), end=date(2024, 1, 1))
    )
    assert len(events) == 100  # the default limit
    assert events[0]["body"]["regione"] == "eq.16" and "and" in events[0]["body"]
    sites = _bare(await facts.monitoring_sites(idrogeo, region=1, active=True, limit=2))
    assert [s["strumentazione_label"] for s in sites] == [["inclinometer"], ["inclinometer"]]
    assert sites[0]["body"] == {"regione": "eq.1", "stato_monitoraggio": "eq.1"}
    assert _bare(await facts.webcams(idrogeo, region=3))[0]["body"] == {"regione": "eq.3"}
    assert _bare(await facts.code_list(idrogeo, "cause")) == {"1": "cause 1"}
    hazard = _bare(await facts.hazard_at(idrogeo, 40.829, 14.617))
    assert hazard["landslide"] == "P3" and hazard["flood"] is None
    near = _bare(await facts.landslides_near(idrogeo, 40.838, 14.63, radius_m=100, limit=1))
    assert [r["id_frana"] for r in near] == ["0"]


async def test_names_are_matched_without_accents() -> None:
    idrogeo = _client()
    assert facts.fold("Sant\u2019Agata de-Goti") == "sant agata de goti"
    assert _bare(await facts.find_area(idrogeo, "forli"))[0]["name"] == "Forlì"
    found = _bare(await facts.find_area(idrogeo, "sant agata de\u2019 goti"))
    assert found[0]["code"] == 62070
    with pytest.raises(ValueError, match="did you mean Bari"):
        await facts.find_area(idrogeo, "Barii")
    with pytest.raises(ValueError, match=r"no comuni named like 'Roma'$"):
        await facts.find_area(idrogeo, "Roma")


async def test_rank_and_compare(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("IDROGEO_DATA_DIR", str(tmp_path))
    idrogeo = _client()
    ranked = await facts.rank_areas(idrogeo, "popfrp3p4p", top=2)
    assert ranked["areas_compared"] == 4  # Sbari has no value
    assert [(r["rank"], r["name"]) for r in ranked["ranking"]] == [
        (1, "Bari"),
        (2, "Altamura"),
    ]
    assert "CC BY 4.0" in ranked["source"]
    lowest = await facts.rank_areas(idrogeo, "popfrp3p4p", region=16, lowest=True)
    assert [r["code"] for r in lowest["ranking"]] == [72004, 72006]
    assert lowest["order"] == "lowest first"
    assert (tmp_path / "pir_comuni" / "72006.json").exists()  # kept for next time
    compared = await facts.compare_areas(idrogeo, "comuni", [72006, 40012])
    assert compared["indicators"][0] == "pop_res021"
    forli = compared["areas"][1]
    assert (forli["name"], forli["pop_res021"], forli["popfr_p3p4"]) == ("Forlì", 10, None)
    picked = await facts.compare_areas(idrogeo, "comuni", [72006], ["pop_res021"])
    assert picked["areas"] == [{"code": 72006, "name": "Bari", "pop_res021": 10}]
    with pytest.raises(ValueError, match="close: popfrp3p4p"):
        await facts.rank_areas(idrogeo, "popfr_p34")
    with pytest.raises(ValueError, match="unknown indicator 'zzz' "):
        await facts.rank_areas(idrogeo, "zzz")
    with pytest.raises(ValueError, match="top must"):
        await facts.rank_areas(idrogeo, "popfrp3p4p", top=0)
    with pytest.raises(ValueError, match="no area found"):
        await facts.rank_areas(idrogeo, "popfrp3p4p", region=99)
    with pytest.raises(ValueError, match="between 1 and 20"):
        await facts.compare_areas(idrogeo, "comuni", [])


def test_catalogue_and_prompts() -> None:
    catalogue = facts.dataset_catalogue()
    assert "frane_piff" in catalogue["landslide_layers"] and "bolzano" in catalogue["areas"]
    assert "CC BY-SA 4.0" in catalogue["licences"]["landslide_layers"]
    assert "Sarno" in facts.area_profile_prompt("Sarno")
    assert "2026-10-01" in facts.recent_events_prompt("Liguria", "2026-10-01")


async def test_warehouse(tmp_path: Path, idrogeo: IdroGEO) -> None:
    from ispra_idrogeo.warehouse import Warehouse

    path = tmp_path / "w.duckdb"
    with pytest.raises(IdrogeoError, match="idrogeo sync"):
        await facts.warehouse_schema(path)
    with Warehouse(path) as warehouse:
        await warehouse.sync(idrogeo, ["frane_piff", "pai_frane"], "molise", tmp_path)
    schema = _bare(await facts.warehouse_schema(path))
    assert {layer["name"] for layer in schema["layers"]} == {"frane_piff", "pai_frane"}
    assert "class" in {c["column"] for c in schema["tables"]["pai_frane"]}
    rows = _bare(
        await facts.warehouse_sql("SELECT class FROM pai_frane ORDER BY 1", warehouse=path)
    )
    assert rows == [{"class": "AA"}, {"class": "P3"}, {"class": "P4"}]
    with pytest.raises(ValueError, match="one SELECT"):
        await facts.warehouse_sql("DELETE FROM pai_frane", warehouse=path)
    with pytest.raises(ValueError):  # the read-only warehouse reads no files
        await facts.warehouse_sql("SELECT * FROM read_text('/etc/hosts')", warehouse=path)


async def test_download(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("IDROGEO_DATA_DIR", str(tmp_path))
    idrogeo = _client()
    path = await facts.download_dataset(idrogeo, "eventi", "puglia", geojson=True)
    assert path.parent == tmp_path
    assert "Mosaicatura" in str(await facts.download_dataset(idrogeo, "idraulica"))


async def test_errors_carry_a_message() -> None:
    idrogeo = _client()
    with pytest.raises(IdrogeoError):
        await facts.landslide_record(idrogeo, "0000000000")
    with pytest.raises(ValueError, match="limit"):
        await facts.search_events(idrogeo, limit=0)
    with pytest.raises(ValueError, match="unknown dataset"):
        await facts.download_dataset(idrogeo, "nothing")


async def test_every_answer_names_its_source_and_licence() -> None:
    idrogeo = _client()
    risk = await facts.area_risk(idrogeo, "italia")
    assert "CC BY 4.0" in risk["source"] and "indicatori di rischio" in risk["source"]
    landslide = await facts.landslide_record(idrogeo, "0017680500")
    assert "CC BY-SA 4.0" in landslide["source"] and "IFFI" in landslide["source"]
    events = await facts.search_events(idrogeo, region=16, limit=2)
    assert events["count"] == 2 and "CC BY-SA 4.0" in events["source"]
    sites = await facts.monitoring_sites(idrogeo, region=1, limit=1)
    assert "monitoring" in sites["source"]
    hazard = await facts.hazard_at(idrogeo, 40.829, 14.617)
    assert "map service" in hazard["source"]
    kept: dict[str, Any] = dict(risk)
    assert kept["pop_idr_p2"] == 6818375 and kept["nome"] == "Italia"  # API fields kept


async def test_check_answer_finds_invented_numbers() -> None:
    risk = _bare(await facts.area_risk(_client(), "italia"))
    good = f"In Italy {risk['pop_idr_p2']:,} people live in flood hazard P2."
    assert facts.check_answer(good, risk) == {"unmatched": [], "misquoted": [], "ok": True}
    bad = facts.check_answer("About 7.4 million people.", risk)
    assert bad == {"unmatched": ["7.4 million"], "misquoted": [], "ok": False}
    residents = f"Italy has {risk['pop_idr_p2']:,} residents."  # a real number, wrong thing
    swapped = facts.check_answer(residents, {**risk, "pop_res021": 58_997_201})
    assert swapped["ok"] is False and swapped["unmatched"] == []
    assert swapped["misquoted"][0]["key"] == "pop_res021"


def test_data_reliability() -> None:
    sarno = _bare(facts.data_reliability("comuni", 65135))
    assert sarno["name"] == "Sarno" and sarno["not_measured"] and sarno["notes"]


async def test_data_freshness() -> None:
    files = _bare(await facts.data_freshness(_client()))
    assert len(files) == 10 and {"filename", "modified", "changed"} <= files[0].keys()
