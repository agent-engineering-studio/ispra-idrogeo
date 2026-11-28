from __future__ import annotations

import json

from ispra_idrogeo.exposure import KEYS, Exposure, from_indicators


def test_the_figures_limen_read() -> None:
    # the answers of Limen's da_indicatori (limen.integrations.idrogeo.esposizione)
    data = {
        "uid": 1001,
        "nome": "Agliè",
        "pop_res021": 2562,
        "popfr_p3p4": 12,
        "popfrp3p4p": 0.47,
        "pop_idr_p2": 30.0,
        "popidp2_p": 1,
        "ed_tot": 900,
        "im_tot": "n.d.",
    }
    found = from_indicators(data)
    assert found == Exposure(
        code="001001",
        name="Agliè",
        residents=2562,
        residents_landslide_p3p4=12,
        residents_landslide_p3p4_pct=0.47,
        residents_flood_p2=30,
        residents_flood_p2_pct=1.0,
        buildings=900,
        businesses=None,  # not a number
        indicators=data,
    )
    assert found is not None
    assert isinstance(found.residents_flood_p2, int)
    assert isinstance(found.residents_flood_p2_pct, float)
    assert found.indicators is not data  # a copy: the record does not change with the answer
    record = found.as_dict()
    assert set(KEYS) < set(record) and record["code"] == "001001"
    assert json.loads(json.dumps(record)) == record


def test_missing_figures_and_missing_code() -> None:
    bare = from_indicators({"uid": 72006, "nome": None, "pop_res021": -1})
    assert bare is not None
    assert (bare.code, bare.name) == ("072006", "")
    # nothing is interpreted: IdroGEO's -1 ("not available") stays as written
    assert bare.residents == -1
    assert (bare.residents_landslide_p3p4, bare.buildings, bare.businesses) == (None, None, None)
    assert from_indicators({"uid": "72006"}) is None
    assert from_indicators({}) is None
