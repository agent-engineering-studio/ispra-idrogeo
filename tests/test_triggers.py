from __future__ import annotations

import json

import httpx

from ispra_idrogeo import IdroGEO
from ispra_idrogeo.triggers import (
    EARTHQUAKE,
    EXTERNAL,
    LABELS,
    OTHER_PHYSICAL,
    RAIN,
    WORKS,
    Trigger,
    summary,
    trigger_of,
    triggering,
    triggers,
)


def _causes(*pairs: tuple[str, object]) -> list[dict[str, object]]:
    return [{"codice": code, "innescante": flag} for code, flag in pairs]


def test_the_triggering_codes_whatever_the_flag_looks_like() -> None:
    # a boolean in some records, a text in others: "false" must not count
    causes = _causes(("12", "false"), ("28", "true"), ("11", True), ("5", False), ("0", True))
    assert triggering(causes) == ("28", "11")
    assert triggering([{"codice": 7}, {"codice": 22, "innescante": "TRUE"}, "x"]) == ("22",)
    assert triggering(None) == () and triggering("11") == () and triggering([]) == ()


def test_the_label_a_list_of_causes_states() -> None:
    rain = trigger_of(_causes(("12", True), ("5", True)), "0210360701")
    assert rain == Trigger("0210360701", "rain", True, ("12", "5"))  # fractured rock is the slope
    assert rain.origin == "coded"
    assert json.loads(json.dumps(rain.as_dict())) == {
        "id": "0210360701",
        "label": "rain",
        "rain_only": True,
        "codes": ["12", "5"],
        "origin": "coded",
    }
    mixed = trigger_of(_causes(("11", "true"), ("18", "true")))  # rain and frost
    assert (mixed.label, mixed.rain_only) == ("rain", False)
    assert trigger_of(_causes(("22", True))).label == "earthquake"
    assert trigger_of(_causes(("35", True), ("48", True))).label == "works"
    assert trigger_of(_causes(("13", True))).label == "other"  # snow melting
    assert trigger_of(_causes(("22", True), ("35", True))).label == "other"  # a mix without rain
    # nothing from outside the slope is marked: not said, whatever is listed
    for causes in (
        None,
        [],
        _causes(("12", False)),  # rain listed, but only as a predisposing cause
        _causes(("5", True), ("28", True)),  # the rock and the river, no external cause
        _causes(("65", True)),  # a code the list does not have
    ):
        found = trigger_of(causes)
        assert (found.label, found.rain_only) == ("unknown", False)
    assert trigger_of(_causes(("65", True))).codes == ("65",)  # still reported as written


def test_the_groups_do_not_overlap() -> None:
    groups = (RAIN, EARTHQUAKE, WORKS, OTHER_PHYSICAL)
    assert sum(len(g) for g in groups) == len(EXTERNAL) == 32
    slope = {str(code) for code in (*range(1, 11), *range(25, 35), 53)}
    assert not slope & EXTERNAL and len(slope | EXTERNAL) == 53  # the 53 causes of the list


async def test_triggers_of_every_dated_landslide() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/frana/searchfilter"
        assert request.url.params["select"] == "id_frana,cause"
        assert "data_certa.not.is.null" in json.loads(request.content)["or"]
        return httpx.Response(
            200,
            json=[
                {"id_frana": "1", "cause": _causes(("11", "true"))},
                {"id_frana": "2", "cause": None},
                {"id_frana": 3, "cause": _causes(("45", True))},
                {"cause": _causes(("11", True))},  # no id: left out
            ],
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    async with IdroGEO(client, api_url="https://idrogeo.isprambiente.it/api/") as idrogeo:
        found = await triggers(idrogeo)
    await client.aclose()
    assert {uid: t.label for uid, t in found.items()} == {"1": "rain", "2": "unknown", "3": "works"}
    assert found["3"].id == "3"
    assert summary(found.values()) == {
        "total": 3,
        "by_label": {"rain": 1, "earthquake": 0, "works": 1, "other": 0, "unknown": 1},
        "rain_only": 1,
        "stated": 2,
    }
    assert tuple(summary([])["by_label"]) == LABELS
