"""Illustrative arithmetic only; this does not represent measured savings."""
from truthlens.benchmarking.cost_model import estimate_cost

print(estimate_cost(population=1000, prevalence=0.062, review_rate=0.2,
    review_minutes=4, hourly_rate=500, setup_cost=1000, qa_rate=0.1, qa_minutes=2))
