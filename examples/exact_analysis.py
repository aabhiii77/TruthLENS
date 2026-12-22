"""Run exact rules on the explicitly synthetic CSV fixture beside this file."""
from pathlib import Path

from truthlens import analyze_file, load_scenario, write_result

here = Path(__file__).resolve().parent
previous, updated = load_scenario("A01")
result = analyze_file(here / "sample_dataset.csv", previous, updated,
                      dataset_id="synthetic-example-only", mode="EXACT")
output = write_result(result, here / "output")
print(f"{len(result.results)} records; {len(result.migration_proposals)} proposals; {output}")
