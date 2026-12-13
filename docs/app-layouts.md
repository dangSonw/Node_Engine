# App layouts

The widget palette contains 38 entries. The 13 entries under **Application · HTML / Android** target the portable layout renderer. The remaining entries provide input, display and layout controls. On Android 15 x86_64 the Settings form applied text, Model Viewer loaded its embedded glTF and responded to a swipe, and Dashboard opened its telemetry controls.

Choose **New project → 2D Application** for an editable settings form or **3D Viewer App** for a mesh with a control panel. Open the project and press **F5** for native Windows Preview. Select the **App** workspace for a larger central preview. **Build Game** uses the existing native C++ build pipeline.

Open **App layouts… → Edit…** to search the widget palette. Double-click a control to insert it at the `<!-- widgets -->` marker. Each insertion receives unique element IDs. Connect UI events and widget nodes to those IDs in the graph. Project images and portable 3D widgets select files under the project's assets directory.

In **Structure**, drag a palette item to the middle of a container or to the edge of a row. Drag existing elements to reorder or reparent them. Select a row to insert into that location or apply an Accent, Muted or Warning variant. Harbor, Forest and Indigo supply the style values. **Undo** and **Redo** share the RML editor history. Use the **RML** tab for precise markup and per-element styling.

**Preview in browser** tests the current markup, including unsaved edits. **Export HTML…** creates an offline page. **Android Studio ZIP…** packages that page in an Android WebView project. Extract the ZIP, open its root in Android Studio, use JDK 17 and Android SDK 35 and run the app. The Gradle 8.9 wrapper downloads build dependencies on the first build. The exported app has no Internet permission.

The portable target runs form controls, tabs and the starter's copy-field action. A `ne-model` element becomes an independently orbitable WebGL model viewport. Local glTF buffers and textures are embedded during export. Use glTF or GLB with ordinary uncompressed geometry and textures. For editable scene logic, use the Windows runtime. Portable export operates on the selected layout and does not compile arbitrary gameplay graphs, physics, custom RML components or RCSS files. The native viewer starter renders one scene with the UI composited over it.

The WebGL viewer embeds Google's @google/model-viewer 4.0.0 under its Apache 2.0 license. The bundled Gradle wrapper retains its license and verifies the distribution checksum.

To run the native 3D game and physics graph on Android, open **examples/AndroidPhysicsCube/AndroidPhysicsCube.nen** and use **Build → Build Android Game APK**. The debug APK in the project's **dist** directory contains arm64-v8a and x86_64 libraries. The native builder uses JDK 17, Android SDK platform 35, build tools 34.0.0 and NDK r27c. Set `ANDROID_HOME`, `ANDROID_NDK_HOME` and `JAVA_HOME` for a custom installation. `NODE_ENGINE_SDL_IMAGE` and `NODE_ENGINE_SDL_MIXER` can point at the unpacked SDL_image 3.4.8 and SDL_mixer 3.2.4 release sources. This workstation already has the tools in `.work/mobile-tools`. Tap the cube preview to drop it again.

The Android game library exports the SDL entry point, its application callbacks
and any JNI entry points. The [linker map](../cmake/android-game.map.txt) lets
the NDK discard unused C++ code from static dependencies. Ninja relinks the
game library when the map changes. After adding a native entry point that a
loader resolves by name, include it in the map and verify it on each target ABI.

For the Android 26 minimum API, the game and SDL libraries use Android packed
relocations. NDK r27c links these libraries with 16 KiB ELF segment alignment.
When changing the toolchain or adding a library, check both the ELF load
segments and the uncompressed library offsets in the final APK. The Android
[page size guide](https://developer.android.com/guide/practices/page-sizes)
describes both checks.

The **Application · HTML / Android** palette includes date, time, color, numeric and file inputs, a validated form, a bound slider, expandable sections, a tree, a filterable list, a modal, telemetry and an annotated model viewer. The telemetry widget accepts two numeric columns of increasing time in seconds and value, with an optional `time,value` header. Enter samples or select a local CSV, play at recorded time, scrub the slider and set the high alarm threshold. The gauge spans the loaded minimum and maximum. Model annotations use model-space positions and surface normals in the RML source.
