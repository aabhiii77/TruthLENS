"""Transparent, currency-local operational cost arithmetic; not commercial pricing."""
from __future__ import annotations

import math


def _nonnegative(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    return float(value)


def estimate_cost(*, population: int, prevalence: float, review_rate: float,
                  review_minutes: float, hourly_rate: float, setup_cost: float = 0,
                  engine_cost_per_1000: float = 0, infrastructure_cost: float = 0,
                  qa_rate: float = 0, qa_minutes: float = 0,
                  approval_minutes: float = 0, missed_record_penalty: float = 0,
                  missed_records: float | None = None) -> dict:
    """Estimate labor + setup + engine + infra + QA + missed-record penalty.

    Approval time is incremental to ordinary review time. QA is an additional
    sample of reviewed items. No reviewer accuracy or commercial realized loss
    is implied by this arithmetic.
    """
    if isinstance(population, bool) or not isinstance(population, int) or population < 0:
        raise ValueError("population must be a non-negative integer")
    vals = {k: _nonnegative(k, v) for k, v in {
        "prevalence": prevalence, "review_rate": review_rate, "review_minutes": review_minutes,
        "hourly_rate": hourly_rate, "setup_cost": setup_cost,
        "engine_cost_per_1000": engine_cost_per_1000, "infrastructure_cost": infrastructure_cost,
        "qa_rate": qa_rate, "qa_minutes": qa_minutes,
        "approval_minutes": approval_minutes, "missed_record_penalty": missed_record_penalty,
    }.items()}
    for k in ("prevalence", "review_rate", "qa_rate"):
        if vals[k] > 1:
            raise ValueError(f"{k} must be between 0 and 1")
    reviews = math.floor(population * vals["review_rate"] + 0.5)
    qa = math.floor(reviews * vals["qa_rate"] + 0.5)
    regular_labor = reviews * vals["review_minutes"] * vals["hourly_rate"] / 60
    approval_labor = reviews * vals["approval_minutes"] * vals["hourly_rate"] / 60
    qa_labor = qa * vals["qa_minutes"] * vals["hourly_rate"] / 60
    engine = population / 1000 * vals["engine_cost_per_1000"]
    missed = 0 if missed_records is None else _nonnegative("missed_records", missed_records)
    penalty = missed * vals["missed_record_penalty"]
    components = {"review_labor": regular_labor, "incremental_approval_labor": approval_labor,
                  "qa_labor": qa_labor, "setup": vals["setup_cost"], "engine": engine,
                  "infrastructure": vals["infrastructure_cost"], "missed_record_penalty": penalty}
    return {"population": population, "reviewed_records": reviews, "qa_records": qa,
            "missed_records": missed_records, "components": components,
            "total_cost": sum(components.values()), "currency": "scenario-defined; no conversion"}


def break_even(*, population: int, manual_review_rate: float, proposed_review_rate: float,
               review_minutes: float, hourly_rate: float, setup_cost: float = 0,
               engine_cost_per_1000: float = 0, infrastructure_cost: float = 0,
               qa_rate: float = 0, qa_minutes: float = 0,
               approval_minutes: float = 0) -> dict:
    common = dict(population=population, prevalence=0, review_minutes=review_minutes,
                  hourly_rate=hourly_rate, qa_minutes=qa_minutes)
    manual = estimate_cost(**common, review_rate=manual_review_rate, qa_rate=0)
    proposed = estimate_cost(**common, review_rate=proposed_review_rate, qa_rate=qa_rate,
                             approval_minutes=approval_minutes,
                             setup_cost=setup_cost, engine_cost_per_1000=engine_cost_per_1000,
                             infrastructure_cost=infrastructure_cost)
    diff = manual["total_cost"] - proposed["total_cost"]
    variable_saving_per_record = ((manual_review_rate - proposed_review_rate) *
                                  review_minutes * hourly_rate / 60 -
                                  proposed_review_rate * approval_minutes * hourly_rate / 60 -
                                  proposed_review_rate * qa_rate * qa_minutes * hourly_rate / 60 -
                                  engine_cost_per_1000 / 1000)
    fixed = setup_cost + infrastructure_cost
    min_n = math.ceil(fixed / variable_saving_per_record) if variable_saving_per_record > 0 else None
    return {"manual_cost": manual["total_cost"], "proposed_cost": proposed["total_cost"],
            "manual_minus_proposed": diff, "status": "BREAK_EVEN_OR_BETTER" if diff >= 0 else "NOT_BREAKEVEN_AT_N",
            "minimum_population_break_even": min_n, "fixed_cost": fixed,
            "variable_saving_per_record": variable_saving_per_record}
