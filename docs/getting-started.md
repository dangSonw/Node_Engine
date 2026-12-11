# Get started on Windows

1. Download the Windows x64 Setup executable and checksum file for your version from [GitHub Releases](https://github.com/dangSonw/Node_Engine/releases). Compare the executable's SHA-256 with the entry in that file.
2. Run Setup on Windows 10 or 11 x64. Use a Vulkan-capable graphics driver for native graphics. Setup installs for the current user and verifies the downloaded Python wheels and optional toolchains. The 1.5.0 Windows installer is unsigned.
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
