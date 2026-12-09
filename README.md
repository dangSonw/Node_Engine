<img src="https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/nodeengine.png" width="84" alt="NodeEngine logo">

# NodeEngine 1.0.0

NodeEngine is a Windows editor for building 2D games, 3D scenes and interactive apps. Connect nodes to define behavior, press **F5** to try it, and build a standalone C++ game. For forms and dashboards, you can export a layout to HTML or package it for Android WebView.

**[Download the Windows x64 installer](https://github.com/dangSonw/Node_Engine/releases/download/v1.0.0/NodeEngine-1.0.0-Windows-x64-Setup.exe)** · [Release notes and SHA-256 checksums](https://github.com/dangSonw/Node_Engine/releases/tag/v1.0.0) · [MIT license](LICENSE)

## Install and run your first project

1. Run Setup on Windows 10 or 11 x64 with a Vulkan-capable graphics driver. Setup installs for the current user and downloads Python and Qt packages over the internet, checking each archive against its SHA-256 digest. The 1.0.0 installer is unsigned.
2. Select **Windows C++ build tools** to compile custom C++ nodes and export games. This downloads about 230 MiB of LLVM-MinGW, CMake and Ninja. The prebuilt runtime can preview the bundled Flappy Bird project on its own.
3. Open **NodeEngine** from the Start menu. Choose **Examples → Flappy Bird**, open the project, press **F5**, click the Game View and press **Space** to flap. Press **Shift+F5** to stop. To make an app, choose **New Project → 2D Application** or **3D Viewer App**.
4. Choose **Build → Build Game** to create a Windows executable. Distribute it with the DLLs, shaders, fonts and assets in its output folder. New projects are saved under **Documents/NodeEngine Projects** by default.

## Screenshots

| Project Browser | Flappy Bird running in the native player |
|---|---|
| ![Project Browser with CubeTest selected](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/project-browser.png) | ![Flappy Bird flying between pipes with a score of two](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/games/flappy.png) |

The template’s `Flap` graph checks whether the bird is alive and the game is running, then sets the bird’s velocity and switches its animation to the flap state. Open the screenshot at full size to follow the connections.

[![The Flap function in the graph editor, with its nodes and connections visible](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/flappy-node-graph.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/flappy-node-graph.png)

| Editing a C++ node | Cube on an FFT water surface | 3D Model Viewer app |
|---|---|---|
| [![The spin node rotates the player and counts updates](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/cpp-node.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/cpp-node.png) | [![A Vulkan frame showing a cube floating on waves](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/cube-water.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/cube-water.png) | [![A 3D model and its form controls in the same window](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/model-viewer.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@23ef5d140cd4c48e02298853c37422640b7e4933/docs/images/release-1.0.0/model-viewer.png) |

## Features and technology

| Area | What you can do |
|---|---|
| Gameplay | Connect typed nodes for input, events, timers, functions, scenes, entities, prefabs and save data. Write custom behavior in C++ nodes. Flappy Bird and Isometric Snake include editable graphs. |
| Applications | Choose from 38 widget palette entries, including 13 for HTML and Android layouts. Build forms, tabs, lists, trees and dialogs, plot CSV data, or embed an annotated glTF model viewer. |
| Scene editing | Transform objects, create primitives and arrays, model with splines and CSG, generate terrain and LOD meshes, and add cameras, colliders, navigation meshes and agents. |
| Rendering | Use cascaded shadows, HDR, bloom, planar mirrors, screen-space reflections, reflection probes, Gerstner or FFT waves, buoyancy, particles and fog. Inspect passes in the Frame Debugger and Profiler. |
| Architecture | The Python editor uses PySide6 and NodeGraphQt. A separate C++ runtime renders through SDL3 GPU and Vulkan. It uses Flecs for entities, Jolt for physics, ozz-animation for animation, Recast/Detour for navigation and RmlUi for in-game interfaces. |

With CubeTest open on Windows, the editor and native preview used about **280 MiB of RAM combined**.

## Platform support and limits

| Target | Scope in 1.0.0 |
|---|---|
| Windows x64 | The editor, native preview and standalone C++ games run on Windows. An exported game runs with its native libraries and assets, independently of the Python editor. |
| Android native | The editor builds **debug APKs** for arm64-v8a and x86_64. Physics and touch input were tested on an Android 15 x86_64 emulator. Physical ARM devices still need verification. Release AAB export is outside the current editor workflow. Builds require JDK 17, Android SDK 35, NDK r27c, and the SDL_image and SDL_mixer sources. |
| HTML and Android WebView | The exporter supports layouts, widget interactions and an embedded WebGL model viewer. Settings, Dashboard and Model Viewer were tested. Use the native runtime for full gameplay graphs and physics. |
| Linux, macOS and iOS | Native packaging from the editor remains unverified. |

Ray queries support object picking and surface placement. Tests covered the Mesa software Vulkan driver and the CPU fallback on Intel Iris Xe. Hardware ray tracing and full-scene path tracing remain unverified. Generated LODs are static meshes that you select manually. [Feature verification by platform (Vietnamese)](docs/backlog-nodeengine.md)

## Documentation

- [Build Flappy Bird node by node (Vietnamese)](docs/games/flappy-bird.md) · [Node reference](docs/node-reference.md) · [Write C++ inside a node](docs/node-code-editor.md)
- [Build an app and export to Android](docs/app-layouts.md) · [Development and architecture notes](DEVELOPMENT.md)
- [Rebuild the Windows installer](packaging/windows/README.md) · [Dependency versions and sources](docs/dependencies.md)

Original NodeEngine code and documentation are available under the [MIT license](LICENSE). Bundled libraries, fonts and tools retain their own licenses. [Third-party notices](THIRD_PARTY.md)
