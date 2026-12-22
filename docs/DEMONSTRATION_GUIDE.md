# TruthLENS demonstration guide

Use the authored two-row CSV and keep both services on loopback. The [quickstart](../README.md#run-the-exact-example-from-source) covers Windows, Python 3.14 and the optional workspace setup.

1. Open the [local workspace](http://127.0.0.1:5173/workspace). Upload [sample_dataset.csv](../examples/sample_dataset.csv) and check the preview.
2. Choose **Toxicity threshold expansion**, compare 0.50 with 0.30, and queue **Exact numerical analysis**. Confirm registration if the workspace asks.
3. Open **Review this run**. Inspect the record scored 0.40. It moves from label 0 to 1. The 0.80 record stays at 1. Save an approval for the changed record after inspecting the evidence.
4. Open **Downloads** and choose **Download approved CSV**. The fixture yields one approved change. The CSV stays separate from the source dataset. Use **Run history** to reopen the result.

To run the same exact comparison without the browser, follow the [CLI and SDK examples](../README.md#run-the-exact-example-from-source). The repository supplies the CSV and policy files. The Python distributions contain the engine, CLI and SDK.

For the research portion, use [the aggregate results](../reports/STAGE_E_VALIDATION_METRICS.csv) and [model card](MODEL_CARD.md). In A01 Setting 1, the model found 25 of 62 affected validation records at 200 reviews and missed 37. Ranking suggestions require human review and give neither probabilities nor proof that a label is wrong. The controlled numerical benchmark cannot establish semantic migration or production performance. Running ML locally requires eligible trusted model artifacts and compatible inputs.
