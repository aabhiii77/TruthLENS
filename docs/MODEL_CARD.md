# DataPrecept model card

**Intended use.** Rank potentially affected records for human review under supported numerical changes. The exact path uses scores when available. The registry limits model use to matching rule signatures. Scores are uncalibrated ranking margins and migration still requires approval.

Phase 4 evaluated 56 configurations across seven distinct training tasks using word unigram and bigram TF-IDF, logistic regression, Complement Naive Bayes and LinearSVC. Vocabulary and estimators fit on training only. Setting 1 uses text. Setting 2 appends the version-matched previous label and demotes transitions ruled out by monotonicity. Validation AP drove selection, with recall at 20% secondary. Records were compared at the same review budgets with matching information. A01 and A02 are inverses and share one Setting 1 fit.

| Task | Validation AP | Baseline AP | Found at 200 | Missed |
|---|---:|---:|---:|---:|
| A01 S1 | .1141 | .0810 | 25 | 37 |
| A02 S2 | .5760 | .4429 | 62 | 0 |

A01 S1's gain interval includes zero. It missed 37 affected records at the 200-review budget. A02 S2's prior-label baseline also found 62 at the same budget. Validation selection can overstate performance elsewhere. [Validation metrics](../reports/STAGE_E_VALIDATION_METRICS.csv)

The registry admits A01–A04 models subject to checksums, runtime and input eligibility. **A03 S2 remains withheld** after a convergence warning. AUTO can fall back to S1. **A05 is LOW_SUPPORT** and has no eligible ML model. Trusted local Joblib files can execute code when loaded. The verified runtime is Python 3.14.7, NumPy 2.5.5, SciPy 1.18.1, scikit-learn 1.10.0 and Joblib 1.6.0. Bundles stay local. Unsupported changes may require abstention or review. Genuine semantic migration, external generalization and subgroup fairness remain unvalidated. Automatic relabeling is disabled.
