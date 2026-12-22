"""Explicitly defined review efficiency metrics."""


def efficiency(population: int, affected: int, reviewed: int, discovered: int) -> dict:
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 0 for x in (population, affected, reviewed, discovered)):
        raise ValueError("counts must be non-negative integers")
    if affected > population or reviewed > population or discovered > min(affected, reviewed):
        raise ValueError("counts are inconsistent")
    missed = affected - discovered
    return {"discovered": discovered, "missed": missed,
            "recall": discovered / affected if affected else None,
            "reviews_per_discovery": reviewed / discovered if discovered else None,
            "discoveries_per_100_reviews": discovered * 100 / reviewed if reviewed else None,
            "review_workload": reviewed / population if population else None,
            "random_expected_discoveries": reviewed * affected / population if population else None}
