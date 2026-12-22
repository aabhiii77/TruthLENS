# TruthLENS licensing decision guide

**[MIT approved for the original TruthLENS work](../LICENSE).** The owner reported creating the original project in 2026 and knows of no employer, client or contributor permissions required. This statement does not establish third-party rights. Publication still requires separate approval.

## Approved terms

The [standard MIT terms](https://opensource.org/license/mit) allow use, modification and distribution, including commercial use. Preserve the copyright and permission notices in copies or substantial portions. See the full text for the warranty disclaimer.

## Third-party materials

- **Civil Comments.** The Google card lists CC0-1.0 and TensorFlow Datasets identifies CC0 for both the data and underlying comments. CC0 can only cover rights the person applying it can waive. Privacy, publicity and other rights may remain relevant. Keep comments, derived rows, ranking outputs and identifiers out of the proposed repository. Preserve attribution in the dataset card as provenance. [Google dataset card](https://huggingface.co/datasets/google/civil_comments) · [TensorFlow Datasets](https://www.tensorflow.org/datasets/catalog/civil_comments) · [CC0 legal code](https://creativecommons.org/publicdomain/zero/1.0/legalcode.en)
- **Authored examples.** The proposed CSV is the explicitly labeled two-record software example. Its paired guideline JSON and test fixtures are source-review material. The owner should confirm they are original and may be distributed under the chosen project license.
- **Models and benchmark artifacts.** Raw or derived data, per-record diagnostics and Joblib files are excluded. A dataset dedication by itself does not establish clearance for every artifact or contributor right. Review provenance, privacy, intended usage and redistribution rights separately before adding any such artifact.
- **Python.** The core project has no third-party runtime requirements. Extras install third-party dependencies with separate terms. Installed release metadata covers the packages present at matching locked versions. NumPy declares multiple licenses, and native wheels may carry additional notices. The build-only `build` release declares MIT. The [locked pyproject-hooks 1.3.3 release](https://pypi.org/project/pyproject-hooks/1.3.3/) declares MIT in its metadata. This confirms the version lookup only. Verify exact distributed package notices before distributing any dependency bundle. [Build 1.6.1 metadata](https://pypi.org/project/build/1.6.1/) · [pyproject-hooks upstream license](https://github.com/pypa/pyproject-hooks/blob/main/LICENSE) · [SciPy upstream license](https://github.com/scipy/scipy/blob/main/LICENSE.txt)
- **Frontend and icons.** The npm lock includes licenses, including MPL-2.0 for Lightning CSS and CC-BY-4.0 for caniuse-lite. Lucide documents ISC and MIT notices for its Feather-derived icons. Confirm what the intended Vite build, CSS and assets actually redistribute. Include any applicable notices for the shipped files. Dependency declarations and lockfiles are included. Vendored modules and built assets are excluded. [Lucide license](https://lucide.dev/license) · [Lightning CSS license](https://github.com/parcel-bundler/lightningcss/blob/master/LICENSE) · [caniuse-lite license](https://github.com/browserslist/caniuse-lite/blob/main/LICENSE)
- **Fonts and images.** Reviewed frontend CSS names local families and fallbacks, including Inter, Space Grotesk, Archivo Black and IBM Plex Mono. The source candidate contains no font binaries, raster or SVG asset files. If a future build embeds fonts or images, obtain provenance and the corresponding notices, and review trademark or other restrictions separately.

## Remaining decisions

1. Confirm rights to any third-party contributions, assets and examples. Approve applicable third-party notices.
2. Review the exact source list, including the license. Keep research records and trained models excluded.
3. Confirm a private security contact and authorize any repository operations separately. Review remote CI before public visibility.
4. Review the final package hashes and authorize any registry upload separately.
