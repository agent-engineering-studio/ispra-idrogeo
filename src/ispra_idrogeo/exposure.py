"""The exposure of a municipality: who lives where the maps say landslide or flood.

IdroGEO's risk indicators (``summary("pir", "comuni", code)``, one answer per
municipality) hold some 130 figures under ISPRA's own short names.
:func:`from_indicators` reads the ones a table of municipalities needs into
an :class:`Exposure` with plain names: residents (2021 census), residents in
landslide hazard P3+P4 and in flood scenario P2, buildings and businesses.

Parsing only: nothing is downloaded here, and no figure is computed. A figure
that is missing or not a number is ``None``; the answer as ISPRA gave it
stays in :attr:`Exposure.indicators`. Indicators are CC BY 4.0.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

#: Where each figure of :class:`Exposure` is read, among IdroGEO's indicators.
KEYS: dict[str, str] = {
    "residents": "pop_res021",
    "residents_landslide_p3p4": "popfr_p3p4",
    "residents_landslide_p3p4_pct": "popfrp3p4p",
    "residents_flood_p2": "pop_idr_p2",
    "residents_flood_p2_pct": "popidp2_p",
    "buildings": "ed_tot",
    "businesses": "im_tot",
}


@dataclass(frozen=True, slots=True)
class Exposure:
    """The people, buildings and businesses of one municipality, and how many are exposed."""

    #: The ISTAT code with six digits: ISPRA's ``uid`` 1001 is ``"001001"``.
    code: str
    name: str
    #: Residents, 2021 census.
    residents: int | None
    #: Residents in PAI landslide hazard P3+P4, and that as a percentage (0-100).
    residents_landslide_p3p4: int | None
    residents_landslide_p3p4_pct: float | None
    #: Residents in flood scenario P2, and that as a percentage (0-100).
    residents_flood_p2: int | None
    residents_flood_p2_pct: float | None
    #: Every building and every business of the municipality, exposed or not.
    buildings: int | None
    businesses: int | None
    #: The indicators as IdroGEO gave them.
    indicators: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        """A plain record, JSON-ready."""
        return asdict(self)


def _int(value: Any) -> int | None:
    return int(value) if isinstance(value, int | float) else None


def _float(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def from_indicators(data: Mapping[str, Any]) -> Exposure | None:
    """The exposure of a municipality from its indicators; ``None`` without a whole ``uid``."""
    code = data.get("uid")
    if not isinstance(code, int):
        return None
    return Exposure(
        code=f"{code:06d}",
        name=str(data.get("nome") or ""),
        residents=_int(data.get(KEYS["residents"])),
        residents_landslide_p3p4=_int(data.get(KEYS["residents_landslide_p3p4"])),
        residents_landslide_p3p4_pct=_float(data.get(KEYS["residents_landslide_p3p4_pct"])),
        residents_flood_p2=_int(data.get(KEYS["residents_flood_p2"])),
        residents_flood_p2_pct=_float(data.get(KEYS["residents_flood_p2_pct"])),
        buildings=_int(data.get(KEYS["buildings"])),
        businesses=_int(data.get(KEYS["businesses"])),
        indicators=dict(data),
    )


__all__ = ["KEYS", "Exposure", "from_indicators"]
