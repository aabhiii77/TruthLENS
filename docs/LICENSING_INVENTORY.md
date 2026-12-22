# Licensing Inventory

**[MIT License](../LICENSE) for the original TruthLENS work.** Public release still requires separate approval. Third-party terms apply independently.

| Material | Current evidence | Distribution decision |
|---|---|---|
| Original TruthLENS work | Owner-approved MIT text and copyright notice in LICENSE | Include the notice with copies or substantial portions. Public release remains pending. |
| Civil Comments source dataset | Phase 1 reports identify the source and CC0-related provenance; full source data and sample caches are excluded from package builds | Not bundled. Users must verify source/card terms and attribution expectations for their use. |
| Derived controlled benchmark | Contains records/text and labels derived from the local source sample | Excluded from wheel/sdist and Git by ignore policy; do not redistribute without source/derived-data rights review. |
| Local trained model files | Local Phase 4 joblib artifacts, provenance/checksums in manifests; third-party source-data rights not independently cleared for redistribution | Excluded from distributions. No model files are bundled. |
| Python dependencies | Pinned runtime/development dependencies are third-party packages | Their respective licenses were not comprehensively audited in Phase 11; consult package metadata/SBOM before release. |
| Frontend dependencies and assets | Existing npm lockfile/dependencies and installed font/assets are separate from Python package | Not included in Python distributions; audit frontend notices/licenses before repository release. |

Public PyPI currently has an unrelated `truthlens` project, so that preferred distribution identifier is occupied. A local alternate name is used; its public availability is not verified. No package-name reservation or publication was attempted. [PyPI truthlens project](https://pypi.org/project/truthlens/).

## Third-party inventory

The project license applies only to original work the owner has authority to license. Review third-party terms separately for the files included in each release.

Civil Comments source documentation corroborates CC0 for the dataset. Generated benchmarks retain derived records and may contain source text. Both benchmarks and Joblib weights are excluded. The two-record CSV and paired guidelines are authored demonstration fixtures subject to final source review. [Dataset evidence](DATASET_CARD.md)

Installed Python metadata records MIT for FastAPI and Pydantic, BSD-3-Clause for scikit-learn, Joblib, Uvicorn and HTTPX, and Apache terms for Datasets and python-multipart. Bundled dependency notices can carry multiple terms. The npm lock contains license metadata on all 278 entries. This inventory is a release review input. Resolve dependencies with missing or composite metadata and confirm notices before distributing a public source snapshot.

The frontend references font families and local fallbacks in CSS. The inspected candidate contains no bundled font/image files. Icons come through the Lucide dependency. Any future font or visual asset must carry documented provenance and redistribution terms.

## Remaining release decisions

Complete the third-party notice and file review before considering publication. [Licensing decision guide](LICENSING_DECISION_GUIDE.md)
