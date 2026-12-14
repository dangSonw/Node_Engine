# Get started on Windows

## Run 2.0.0 from source

Use the [v2.0.0 source tag](https://github.com/dangSonw/Node_Engine/tree/v2.0.0) for the editor, CLI and native preview. The [Windows downloads for 1.7.0](release-1.7.0.md#windows-downloads) belong to an earlier build.

1. On Windows x64, install Python 3.13, CMake 3.30 or newer, Ninja and LLVM-MinGW UCRT x64. Use a Vulkan-capable driver for the native viewer.
2. Populate `deps/` with the [matching native dependencies](dependencies.md). The [Windows staging manifest](../packaging/windows/stage.py) lists the SDK directories. Keep the original versioned folder names.
3. From the repository root, create the environment, build the native hosts and open the project manager.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m tools.build --project examples/core_demo/project.json --build-directory build
.\.venv\Scripts\python.exe -m editor.main
```

For Live App Designer, install the matching optional WebEngine package with `.\.venv\Scripts\python.exe -m pip install PySide6-Addons==6.12.0 PySide6-WebEngine==6.12.0.140`. For a distributable Windows installer see [Windows packaging](../packaging/windows/README.md).

Open a copy of [Willowmere](../examples/Willowmere/Willowmere.nen) or create a new blank project. Press **F5** to play and **Shift+F5** to stop. Saving an older `.nen` file updates its minimum engine version to 2.0.0. Keep the original for use with 1.x. [What's new](release-2.0.0.md)

## Use an earlier Windows installer

1. Download the Windows x64 Setup executable and checksum file for your version from [GitHub Releases](https://github.com/dangSonw/Node_Engine/releases). Compare the executable's SHA-256 with the entry in that file.
2. Run Setup on Windows 10 or 11 x64. Use a Vulkan-capable graphics driver for native graphics. Setup installs for the current user and verifies the downloaded Python wheels and optional toolchains. The 1.7.0 Windows installer is unsigned.
3. Select **Live App Designer** for interactive app editing and **Windows C++ build tools** for custom C++ nodes and standalone game builds. Setup supports [offline archives](../packaging/windows/README.md).
4. Open **NodeEngine** from the Start menu. Choose **Examples → Flappy Bird**, open the project and press **F5**. Click the Game View and press **Space** to flap. Press **Shift+F5** to stop. **Build → Build Game** exports the executable, libraries and assets into a folder that you can distribute together.
5. For a mobile app, create a **Portable App** and press **F5**. Edit a control in the Designer and save the project. See the [Designer and Android guide](live-app.md) for APK signing, installation and testing on an emulator.

## Platform support

| Target | Available workflow |
|---|---|
| Windows x64 | Editor, native preview and standalone C++ games. An exported game includes its runtime libraries and assets. |
| Browser and Android WebView | Export a portable layout to offline HTML, an Android Studio project, a debug APK or a signed release APK. Includes supported form controls, app scripts and an optional embedded WebGL model viewer. |
| Native Android games | Build debug APKs for arm64-v8a and x86_64. Physics and touch input have been exercised on an Android 15 x86_64 emulator. Physical ARM devices and native release AAB export remain outside that verification. See [native Android prerequisites](app-layouts.md). |
| Linux, macOS and iOS | Native packaging through the editor remains unverified. |

## Editor and game screenshots

| Project browser | Flappy Bird running in the native player |
|---|---|
| ![Choosing a project](images/release-1.0.0/project-browser.png) | ![Flappy Bird](images/games/flappy.png) |

The Flap function checks whether the bird is alive and the game is running, then sets its velocity and switches its animation.

![Flap node graph](images/release-1.0.0/flappy-node-graph.png)

| C++ node editor | FFT water surface | 3D model viewer |
|---|---|---|
| ![A custom spin node](images/release-1.0.0/cpp-node.png) | ![Cube floating on waves](images/release-1.0.0/cube-water.png) | ![Model and form controls](images/release-1.0.0/model-viewer.png) |
