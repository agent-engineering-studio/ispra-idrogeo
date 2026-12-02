"""A calibration set: the dated landslides a rainfall threshold or a backtest is fitted on.

:func:`~ispra_idrogeo.dated.dated_landslides` says *when* and *where*,
:func:`~ispra_idrogeo.triggers.triggers` says *what set it off*. A threshold
needs both, and every study used to join them its own way. :func:`calibration_set`
joins them once and gives three groups, never fewer:

- **landslides**: the ones whose stated trigger is asked for (``rain`` by
  default);
- **unknown**: the ones whose trigger is not stated. Every event of
  ``opendata("eventi")`` is here, because the events carry no cause. They are
  kept apart, not dropped: a study that leaves them out declares it, one that
  takes them in knows it takes landslides nobody said rain set off;
- **excluded**: a stated trigger that was not asked for (an earthquake,
  works, another cause; with ``rain_only=True``, rain with something else).

Each landslide keeps its date and its precision (dated to the day or the
hour by default), the accuracy of its point (``None`` for IFFI, which states
none), its source and its region. :attr:`CalibrationSet.by_region` counts the
three groups per region, and a region with fewer landslides than
``min_per_region`` is listed in :attr:`CalibrationSet.too_few`, so a fit
reports it instead of hiding it. :attr:`CalibrationSet.criteria` is the
selection as asked, to be written next to the fit.

Twins (:func:`~ispra_idrogeo.dated.twins`, an IFFI record and an event
probably the same landslide) are counted once by default. Of a pair, the IFFI
record stays when it states a trigger, since the trigger is what a
calibration needs; otherwise the event stays, since it states the accuracy of
its point.

Counted on 2 December 2026, with the defaults: of 29,826 dated landslides,
120 twins dropped, 3,775 set off by rain, 8,132 unknown, 542 excluded.
Trentino-Alto Adige holds 2,751 of the 3,775; with ``min_per_region=30``,
twelve regions have too few (Liguria 9, Toscana 23, Sicilia 0).

Nothing is guessed: no date, no trigger, no point is filled in. Both sources
are CC BY-SA 4.0.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

from ispra_idrogeo.client import IdroGEO
from ispra_idrogeo.dated import (
    RECORD_KEYS,
    DatedLandslide,
    Source,
    dated_landslides,
    select,
    twins,
)
from ispra_idrogeo.sources import REGION_NAMES
from ispra_idrogeo.triggers import LABELS, Label, Trigger, triggers

#: The fewest landslides a region needs not to be listed in
#: :attr:`CalibrationSet.too_few`: the fewest a frequentist threshold fit can
#: take at all. A threshold worth using wants many more; pass your own.
MIN_PER_REGION = 3
#: The triggers fitted on unless asked otherwise.
DEFAULT_LABELS: tuple[Label, ...] = ("rain",)
#: The keys of :meth:`CalibrationLandslide.as_dict`, in order.
CALIBRATION_KEYS: tuple[str, ...] = (*RECORD_KEYS, "trigger", "rain_only", "trigger_codes")

Group = Literal["landslides", "unknown", "excluded"]


@dataclass(frozen=True, slots=True)
class CalibrationLandslide:
    """One dated landslide with what set it off, as far as its source says."""

    landslide: DatedLandslide
    #: ``"unknown"`` when the source states no trigger (every event).
    trigger: Label
    #: Rain is the only external cause marked as triggering.
    rain_only: bool
    #: The codes marked as triggering, as written; empty when none is stated.
    trigger_codes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        """A plain record with the keys of :data:`CALIBRATION_KEYS`: the keys of
        :meth:`DatedLandslide.as_dict` and the three of the trigger.
        """
        out = self.landslide.as_dict()
        out.update(
            trigger=self.trigger, rain_only=self.rain_only, trigger_codes=list(self.trigger_codes)
        )
        return out


@dataclass(frozen=True, slots=True)
class RegionCount:
    """How many landslides of one region are in each group."""

    #: ISTAT code, ``None`` for landslides whose source gives no region.
    region: int | None
    name: str | None
    landslides: int
    unknown: int
    excluded: int
    #: ``landslides`` is at least the ``min_per_region`` asked for.
    enough: bool


@dataclass(frozen=True, slots=True)
class CalibrationSet:
    """The landslides to fit on, the ones kept apart, and how many per region."""

    landslides: tuple[CalibrationLandslide, ...]
    unknown: tuple[CalibrationLandslide, ...]
    excluded: tuple[CalibrationLandslide, ...]
    by_region: tuple[RegionCount, ...]
    #: The selection as asked, and what it found: write it next to the fit.
    criteria: dict[str, Any] = field(default_factory=dict)

    @property
    def too_few(self) -> tuple[int | None, ...]:
        """The regions with fewer landslides to fit on than ``min_per_region``."""
        return tuple(r.region for r in self.by_region if not r.enough)

    def as_dict(self) -> dict[str, Any]:
        """The whole set as plain records, JSON-ready."""
        return {
            "criteria": self.criteria,
            "counts": {
                "landslides": len(self.landslides),
                "unknown": len(self.unknown),
                "excluded": len(self.excluded),
            },
            "by_region": [
                {
                    "region": r.region,
                    "name": r.name,
                    "landslides": r.landslides,
                    "unknown": r.unknown,
                    "excluded": r.excluded,
                    "enough": r.enough,
                }
                for r in self.by_region
            ],
            "too_few": list(self.too_few),
            "landslides": [c.as_dict() for c in self.landslides],
            "unknown": [c.as_dict() for c in self.unknown],
            "excluded": [c.as_dict() for c in self.excluded],
        }


def build_calibration_set(
    found: Iterable[DatedLandslide],
    stated: Mapping[str, Trigger],
    *,
    labels: Collection[Label] = DEFAULT_LABELS,
    rain_only: bool = False,
    since: date | None = None,
    until: date | None = None,
    region: int | None = None,
    max_interval_days: int | None = 1,
    max_position_m: int | None = None,
    movements: Collection[int] | None = None,
    drop_twins: bool = True,
    min_per_region: int = MIN_PER_REGION,
) -> CalibrationSet:
    """The calibration set of landslides already read, with the triggers already read.

    ``stated`` is :func:`~ispra_idrogeo.triggers.triggers`: IFFI ids to their
    trigger. A landslide that is not in it, and every event, is ``unknown``.
    ``labels`` are the triggers to fit on, any of ``rain``, ``earthquake``,
    ``works``, ``other``; ``unknown`` is never one of them, it is a group of
    its own. ``rain_only`` moves rain named with another external cause to
    ``excluded``. ``movements`` keeps only those IFFI movement types (the
    ``tipo_movimento`` codes); the other filters are those of
    :func:`~ispra_idrogeo.dated.select`, applied after the twins are dropped.
    """
    wanted = set(labels)
    if not wanted or not wanted <= set(LABELS) - {"unknown"}:
        raise ValueError(
            "labels must be one or more of rain, earthquake, works, other: "
            "'unknown' is kept apart, never fitted on"
        )
    if min_per_region < 0:
        raise ValueError("min_per_region must be 0 or more")

    def with_trigger(d: DatedLandslide) -> CalibrationLandslide:
        t = stated.get(d.id) if d.source == "iffi" else None
        if t is None:
            return CalibrationLandslide(d, "unknown", False)
        return CalibrationLandslide(d, t.label, t.rain_only, t.codes)

    every = list(found)
    pairs = twins(every) if drop_twins else []
    gone = set()
    for record, event in pairs:
        gone.add(id(event) if with_trigger(record).trigger != "unknown" else id(record))
    kept = select(
        (d for d in every if id(d) not in gone),
        since=since,
        until=until,
        region=region,
        max_interval_days=max_interval_days,
        max_position_m=max_position_m,
    )
    if movements is not None:
        allowed = set(movements)
        kept = [d for d in kept if d.movement in allowed]

    groups: dict[Group, list[CalibrationLandslide]] = {
        "landslides": [],
        "unknown": [],
        "excluded": [],
    }
    for d in sorted(kept, key=lambda d: (d.start, d.source, d.id)):
        c = with_trigger(d)
        if c.trigger == "unknown":
            groups["unknown"].append(c)
        elif c.trigger in wanted and (not rain_only or c.trigger != "rain" or c.rain_only):
            groups["landslides"].append(c)
        else:
            groups["excluded"].append(c)

    regions = {c.landslide.region for g in groups.values() for c in g}
    by_region = tuple(
        RegionCount(
            region=code,
            name=REGION_NAMES.get(code) if code is not None else None,
            landslides=(n := _count(groups["landslides"], code)),
            unknown=_count(groups["unknown"], code),
            excluded=_count(groups["excluded"], code),
            enough=n >= min_per_region,
        )
        for code in sorted(regions, key=lambda r: (r is None, r or 0))
    )
    criteria: dict[str, Any] = {
        "labels": sorted(wanted, key=LABELS.index),
        "rain_only": rain_only,
        "since": since.isoformat() if since else None,
        "until": until.isoformat() if until else None,
        "region": region,
        "max_interval_days": max_interval_days,
        "max_position_m": max_position_m,
        "movements": sorted(movements) if movements is not None else None,
        "drop_twins": drop_twins,
        "twins_dropped": len(gone),
        "min_per_region": min_per_region,
        "dated": len(every),
    }
    return CalibrationSet(
        landslides=tuple(groups["landslides"]),
        unknown=tuple(groups["unknown"]),
        excluded=tuple(groups["excluded"]),
        by_region=by_region,
        criteria=criteria,
    )


async def calibration_set(
    idrogeo: IdroGEO,
    *,
    sources: Sequence[Source] = ("iffi", "eventi"),
    labels: Collection[Label] = DEFAULT_LABELS,
    rain_only: bool = False,
    since: date | None = None,
    until: date | None = None,
    region: int | None = None,
    max_interval_days: int | None = 1,
    max_position_m: int | None = None,
    movements: Collection[int] | None = None,
    drop_twins: bool = True,
    min_per_region: int = MIN_PER_REGION,
    directory: Path | None = None,
) -> CalibrationSet:
    """The dated landslides to fit a threshold or run a backtest on, with their trigger.

    Reads :func:`~ispra_idrogeo.dated.dated_landslides` and, when IFFI is
    among the ``sources``, :func:`~ispra_idrogeo.triggers.triggers` (two
    requests to the API, a few seconds each, and the events file into
    ``directory``). The defaults keep landslides dated to the day or the hour
    that rain set off; see :func:`build_calibration_set` for every option.

    ``max_position_m`` leaves out every IFFI record, which states no accuracy
    of its point, and so every landslide with a stated trigger: with it, the
    set holds only events, all of them in :attr:`CalibrationSet.unknown`.
    """
    found = await dated_landslides(idrogeo, sources=sources, directory=directory)
    stated = await triggers(idrogeo) if "iffi" in sources else {}
    result = build_calibration_set(
        found,
        stated,
        labels=labels,
        rain_only=rain_only,
        since=since,
        until=until,
        region=region,
        max_interval_days=max_interval_days,
        max_position_m=max_position_m,
        movements=movements,
        drop_twins=drop_twins,
        min_per_region=min_per_region,
    )
    result.criteria["sources"] = list(sources)
    return result


def _count(items: Iterable[CalibrationLandslide], region: int | None) -> int:
    return sum(1 for c in items if c.landslide.region == region)


__all__ = [
    "CALIBRATION_KEYS",
    "DEFAULT_LABELS",
    "MIN_PER_REGION",
    "CalibrationLandslide",
    "CalibrationSet",
    "RegionCount",
    "build_calibration_set",
    "calibration_set",
]
