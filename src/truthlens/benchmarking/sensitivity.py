"""Deterministic one-way scenario grid for disclosed assumptions."""
from truthlens.benchmarking.cost_model import estimate_cost


def cost_grid(base: dict, axes: dict) -> list[dict]:
    rows = []
    for key, values in axes.items():
        if key not in base or not isinstance(values, list) or not values:
            raise ValueError(f"invalid sensitivity axis: {key}")
        for value in values:
            scenario = dict(base)
            scenario[key] = value
            result = estimate_cost(**scenario)
            rows.append({"parameter": key, "value": value, "total_cost": result["total_cost"]})
    return rows
