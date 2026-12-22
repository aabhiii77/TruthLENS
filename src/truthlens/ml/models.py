"""Bounded candidate model construction."""
from sklearn.linear_model import LogisticRegression
from sklearn.naive_bayes import ComplementNB
from sklearn.svm import LinearSVC


def candidates(family, config, seed):
    if family == "M01":
        return [("C", x, LogisticRegression(C=x, class_weight="balanced", max_iter=1000, random_state=seed)) for x in config["families"][family]["C"]]
    if family == "M02":
        return [("alpha", x, ComplementNB(alpha=x)) for x in config["families"][family]["alpha"]]
    if family == "M03":
        return [("C", x, LinearSVC(C=x, class_weight="balanced", max_iter=1000, random_state=seed)) for x in config["families"][family]["C"]]
    raise ValueError(f"unsupported model family: {family}")


def scores(estimator, matrix):
    if hasattr(estimator, "decision_function"):
        values = estimator.decision_function(matrix)
    else:
        values = estimator.predict_log_proba(matrix)[:, 1]
    return [float(value) for value in values]
