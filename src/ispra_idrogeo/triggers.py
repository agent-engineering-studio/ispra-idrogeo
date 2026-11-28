"""What set a dated landslide off: rain, an earthquake, works, something else, or not said.

A rainfall threshold must be checked on landslides that rain set off. IFFI
says it for some: every record can list its causes (the code list ``cause``,
54 codes in four groups), and marks the ones that triggered the landslide
(``innescante``) apart from the ones that only prepared it. The search
returns the list for every dated record in one request.

:func:`triggers` reads it and gives one :class:`Trigger` per landslide, with
a label in the five words Limen uses for its press events: ``rain``,
``earthquake``, ``works``, ``other``, ``unknown``. Nothing is guessed: the
label comes from the codes, and :attr:`Trigger.origin` says so.

Counted on 28 November 2026, on the 10,822 IFFI landslides dated to the day:
4,686 (43%) have a triggering cause. Rain is among them for 3,775 (alone for
3,408); 92 name works only, 46 an earthquake, 404 another physical cause
(frost, wetting and drying, snowmelt) or a mix without rain, and 369 name no
external cause (fractured rock, a river eroding the toe) or a code that is
not in the list. The other 6,136 say nothing. It follows the regions:
Trentino-Alto Adige marks a trigger on 57% of its dated landslides,
Friuli-Venezia Giulia on 4%.

Not here: the events (``opendata("eventi")``) carry no cause at all, so half
of the landslides dated to the day since 2018 have no trigger. And
``unknown`` means "not said", not "not rain": leaving those out of a study
is a choice to declare.

Two traps, handled here: ``innescante`` arrives as a JSON boolean in some
records and as the text ``"true"`` or ``"false"`` in others; and a few causes
carry a code that the code list does not have (``65``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from typing import Any, Literal

from ispra_idrogeo.client import IdroGEO

Label = Literal["rain", "earthquake", "works", "other", "unknown"]
LABELS: tuple[Label, ...] = ("rain", "earthquake", "works", "other", "unknown")

#: Codes of the list ``cause`` (28 November 2026): short and intense rain, and
#: exceptional prolonged rain.
RAIN = frozenset({"11", "12"})
#: Earthquake, volcanic eruption, bradyseism.
EARTHQUAKE = frozenset({"22", "23", "50"})
#: The group "antropiche": cuts and loads, reservoirs, irrigation, farming,
#: drains and pipes, forestry, quarries and mines, waste, vibrations, fires.
WORKS = frozenset(str(code) for code in range(35, 50))
#: The other codes of the group "fisiche": snow and ice melting, permafrost,
#: frost, water levels, heat, wetting and drying, salt, a lake's sill, storm
#: surges, karst.
OTHER_PHYSICAL = frozenset({*(str(code) for code in range(13, 22)), "24", "51", "52"})
#: Every code that names something from outside the slope. The groups
#: "intrinseche" (1-10) and "geomorfologiche" (25-34, 53) describe the slope
#: itself: a record that marks only those as triggering names no trigger.
EXTERNAL = RAIN | EARTHQUAKE | WORKS | OTHER_PHYSICAL


@dataclass(frozen=True, slots=True)
class Trigger:
    """What IFFI says set one landslide off."""

    #: The IFFI id, the ``id`` of the ``DatedLandslide`` with source ``"iffi"``.
    id: str
    label: Label
    #: Rain is the only external cause marked as triggering.
    rain_only: bool
    #: The codes marked as triggering, as written, in the record's order.
    codes: tuple[str, ...]
    #: Where the label comes from: the codes of the record, read by a rule.
    origin: Literal["coded"] = "coded"

    def as_dict(self) -> dict[str, Any]:
        """A plain record, JSON-ready."""
        out = asdict(self)
        out["codes"] = list(self.codes)
        return out


def triggering(causes: Any) -> tuple[str, ...]:
    """The codes of a record's ``cause`` list that are marked as triggering.

    ``innescante`` counts when it is ``True`` or the text ``"true"``; code
    ``"0"`` ("n.d.") is not a cause. Anything that is not a list gives none.
    """
    if not isinstance(causes, list):
        return ()
    found = []
    for cause in causes:
        if not isinstance(cause, Mapping):
            continue
        flag, code = cause.get("innescante"), str(cause.get("codice", "")).strip()
        if (flag is True or str(flag).lower() == "true") and code not in ("", "0"):
            found.append(code)
    return tuple(found)


def trigger_of(causes: Any, id: str = "") -> Trigger:
    """The trigger a ``cause`` list states.

    ``rain`` when a rain code is among the triggering ones, whatever else is;
    :attr:`Trigger.rain_only` says whether it is alone. Without rain:
    ``earthquake`` or ``works`` when only one of them is named, ``other`` for
    another physical cause or a mix. ``unknown`` when no external cause is
    marked as triggering: an empty list, only causes of the slope itself, or
    a code the list does not have.
    """
    codes = triggering(causes)
    external = {code for code in codes if code in EXTERNAL}
    label: Label
    if external & RAIN:
        label = "rain"
    elif not external:
        label = "unknown"
    elif external <= EARTHQUAKE:
        label = "earthquake"
    elif external <= WORKS:
        label = "works"
    else:
        label = "other"
    return Trigger(id=id, label=label, rain_only=bool(external) and external <= RAIN, codes=codes)


async def triggers(idrogeo: IdroGEO) -> dict[str, Trigger]:
    """The trigger of every dated IFFI landslide, by IFFI id: one request, a few seconds.

    The ids are the ``id`` of the IFFI records of
    :func:`ispra_idrogeo.dated.dated_landslides`. A landslide that is not
    here, and every event, has no trigger stated: treat it as ``unknown``.
    """
    from ispra_idrogeo.dated import _DATED

    rows = idrogeo.iter_landslides(dict(_DATED), select=["id_frana", "cause"], page_size=100_000)
    return {
        (uid := str(row["id_frana"])): trigger_of(row.get("cause"), uid)
        async for row in rows
        if row.get("id_frana") is not None
    }


def summary(found: Iterable[Trigger]) -> dict[str, Any]:
    """Counts by label, and how many name rain alone."""
    items = list(found)
    by = {label: sum(1 for t in items if t.label == label) for label in LABELS}
    return {
        "total": len(items),
        "by_label": by,
        "rain_only": sum(1 for t in items if t.rain_only),
        "stated": len(items) - by["unknown"],
    }


__all__ = [
    "EARTHQUAKE",
    "EXTERNAL",
    "LABELS",
    "OTHER_PHYSICAL",
    "RAIN",
    "WORKS",
    "Label",
    "Trigger",
    "summary",
    "trigger_of",
    "triggering",
    "triggers",
]
