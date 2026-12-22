"""Compare the bundled A01 policy pair using the public Python SDK."""
from truthlens import compare_guidelines, load_scenario

previous, updated = load_scenario("A01")
print(compare_guidelines(previous, updated))
