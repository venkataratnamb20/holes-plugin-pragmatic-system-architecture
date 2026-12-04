"""Deterministic architecture calculators (book Steps 3, 4, 6 and 7).

Pure functions return frozen dataclasses that keep every intermediate value, so users
(and skills) can show the working instead of doing mental arithmetic:

* :mod:`~pragmatic_arch.calc.sla` — allowed downtime (conventions ``365``, ``book``,
  ``365.2425``), composite availability, monthly downtime budget, downtime cost.
* :mod:`~pragmatic_arch.calc.capacity` — RPS (average, peak, 3x check), threads and
  instances, storage (growth and worst case), capacity runway.
* :mod:`~pragmatic_arch.calc.economics` — migration payback, licence break-even,
  component cost share, scale-vs-extract P&L.
* :mod:`~pragmatic_arch.calc.expr` — the safe ``serial(...)``/``parallel(...)`` parser.

Every result carries :class:`~pragmatic_arch.calc.common.Note` entries tagged ``book`` or
``plugin-default``. Invalid input raises :class:`~pragmatic_arch.calc.common.CalcInputError`.
The ``pa sla|capacity|economics`` commands live in :mod:`pragmatic_arch.calc.cli`.

Examples:
    >>> from pragmatic_arch.calc import allowed_downtime, size_instances
    >>> allowed_downtime(99.99).periods[0].human
    '52m 33.6s'
    >>> size_instances(730, 100, threads_per_instance=4).instances
    19
"""

from __future__ import annotations

from pragmatic_arch.calc.capacity import (
    estimate_rps,
    runway,
    size_instances,
    storage_growth,
    storage_worst_case,
)
from pragmatic_arch.calc.common import BOOK, PLUGIN, CalcInputError, Note
from pragmatic_arch.calc.economics import (
    component_share,
    license_break_even,
    payback,
    scale_vs_extract,
)
from pragmatic_arch.calc.sla import (
    allowed_downtime,
    composite,
    downtime_budget,
    downtime_cost,
    downtime_table,
)

__all__ = [
    "BOOK",
    "PLUGIN",
    "CalcInputError",
    "Note",
    "allowed_downtime",
    "component_share",
    "composite",
    "downtime_budget",
    "downtime_cost",
    "downtime_table",
    "estimate_rps",
    "license_break_even",
    "payback",
    "runway",
    "scale_vs_extract",
    "size_instances",
    "storage_growth",
    "storage_worst_case",
]
