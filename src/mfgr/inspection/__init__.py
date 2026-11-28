"""Inspection planning: characteristics, default tolerances, gauges, sampling.

Entry points:
    draft_plan(part, geo, routing) -> InspectionPlan
    coverage_gaps(geo, plan) -> list[str]   # empty == every toleranced feature is covered
"""

from .plan import coverage_gaps, draft_plan

__all__ = ["coverage_gaps", "draft_plan"]
