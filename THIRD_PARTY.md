# Third-party components in NodeEngine 2.0.0

The project-level MIT license covers original NodeEngine code, documentation and its node-link app mark. Third-party code, fonts, binaries and artwork retain their own copyright notices and terms. Keep the applicable notices with redistributed builds.

| Component | Where to find the terms and sources |
|---|---|
| Esprima for Python 4.0.1 | The editor uses this BSD-2-Clause parser for JavaScript formula imports. Source and copyright notices are included in `python/Lib/site-packages/esprima/`. [Esprima for Python](https://github.com/Kronuz/esprima-python) |
| SDL3, SDL_image, SDL_mixer | zlib licenses in the native dependency bundle and installed `build/licenses`. SDL3 has local Windows focus and GPU timing patches under `cmake/`. [SDL](https://github.com/libsdl-org/SDL), [SDL_image](https://github.com/libsdl-org/SDL_image), [SDL_mixer](https://github.com/libsdl-org/SDL_mixer) |
| RmlUi, FreeType and Roboto Mono | RmlUi MIT with a local checkpoint adapter, FreeType under the FreeType License, font copyright and license from the RmlUi sample. The build carries all three notices in `build/licenses/`. [RmlUi](https://github.com/mikke89/RmlUi) |
| Flecs, Jolt, ozz-animation, GLM, fastgltf, nlohmann/json, PicoSHA2 | See the source package notices under `deps/`, `runtime/third_party/`, `packaging/windows/licenses/` and the native dependency archive. [Versions and provenance](docs/dependencies.md) |
| simdjson | Used by fastgltf. Apache License 2.0. [License copy](packaging/windows/licenses/simdjson.txt) |
| Recast/Detour, Dear ImGui, ImGuizmo | Upstream source, license and revision are retained in their respective vendored directories under `deps/`. |
| SDL_gpu_examples shader portions | Author and zlib notice in [runtime/shaders/LICENSE](runtime/shaders/LICENSE). |
| Willowmere rocks and terrain | The scanned boulder and photographed ground textures are CC0 assets from Poly Haven. [Artists and source assets](examples/Willowmere/assets/CREDITS.md) |
| Google model-viewer, Android Gradle wrapper | Bundled viewer and wrapper retain their respective Apache 2.0 notices. [Viewer](editor/assets/model-viewer/LICENSE) · [Wrapper](editor/assets/android-layout/LICENSE) |
| CPython for Windows | Official embeddable CPython distribution. Its license and bundled component notices are in the installed `python/LICENSE.txt`. [CPython](https://www.python.org/downloads/windows/) |
| Qt, PySide6 and Shiboken6 | Setup downloads the original wheels directly from PyPI and checks their pinned hashes. Qt binaries remain separate and replaceable. Consult the licenses in the wheels, including module-specific exceptions and third-party notices. [Qt licensing](https://doc.qt.io/qt-6/licensing.html) · [Qt source](https://download.qt.io/official_releases/qt/) · [Qt for Python source](https://download.qt.io/official_releases/QtForPython/) |
| NodeGraphQt, Qt.py, NumPy, Jinja2, MarkupSafe, PyYAML, Trimesh, manifold3d, fast-simplification, Rtree, setuptools and supporting Python packages | Setup downloads the original pinned wheels from PyPI. Distribution metadata and license files remain in `python/Lib/site-packages/`. The [wheel manifest](packaging/windows/wheels.json) records exact filenames, origin URLs, lengths and SHA-256 digests. |
| Optional LLVM-MinGW, CMake and Ninja | Setup downloads the upstream archives into `toolchains/`. Their licenses accompany the respective tools. [Versions, origins and hashes](packaging/windows/toolchains.json) |

The installer uses Inno Setup. [Inno Setup](https://jrsoftware.org/isinfo.php). Android build tools and smartphone SDK distributions are installed separately. Check the licenses of your project's own imported models, audio, textures and fonts before distributing a game.
