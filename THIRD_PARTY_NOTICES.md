# DataPrecept third-party notices

These notices cover the source tree. The Python wheel and source distribution have a separate content scope described below.

| Component | Provenance and terms | Distribution scope |
|---|---|---|
| Original TruthLENS implementation, documentation and authored example | Owner-approved [MIT license](LICENSE). The two-row CSV was authored for the exact demo. | Include the approved original files and their license. |
| Lucide React 1.89.0 | Upstream ISC and Feather-derived MIT notices from the installed locked package. [Verbatim notice](notices/lucide-react-1.89.0-LICENSE.txt) · [Upstream terms](https://lucide.dev/license) | Source imports icon components. The proposal includes the notice and excludes dependency code and compiled frontend assets. |
| React, React DOM and React Router | Installed through npm from the versions in the frontend lock. Their package metadata declares MIT. [Frontend lock](frontend/package-lock.json) | Dependency declarations and lock only. Review bundled notices from exact artifacts before distributing a compiled website. |
| Build tools and other npm dependencies | Vite, Tailwind CSS, TypeScript, ESLint, Vitest, testing libraries and transitive packages are installed separately. The lock records their declared licenses. It includes MPL-2.0 and CC-BY-4.0 entries. | Review the actual shipped files and each applicable notice if the proposed scope expands to vendored packages or a frontend bundle. |
| Python dependencies and build tooling | Python API, research and development dependencies are resolved separately. [Python lock](uv.lock) · [License inventory](docs/LICENSING_INVENTORY.md) | The 0.1.0 wheel and sdist have no bundled dependency wheels or native libraries. Optional dependency declarations remain in package metadata. The core has no third-party runtime dependencies. |
| Typeface names and design assets | CSS names font families with system fallbacks. The source proposal contains no font files, icon SVG files, photos or screenshots. | Review provenance and rights for any future media or font asset separately. |
| Civil Comments and trained models | The project credits the dataset and documents its use. [Dataset card](docs/DATASET_CARD.md) · [Model card](docs/MODEL_CARD.md) | Only the authored fixture and aggregate validation metrics appear in the proposal. Research records, fitted weights, vocabularies and record-level predictions stay outside these distributions. |

The inspected Python archives contain original package code, metadata and LICENSE. The Lucide notice belongs to the source proposal because the Python archives exclude the frontend. A future compiled frontend bundle needs an inventory derived from that build and the exact upstream notices for the code included.
