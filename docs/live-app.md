# Live App Designer

Open a **Portable App** from the project manager and press **F5**. For an existing scene with a portable UI template, choose **Build → Live App Designer** (Ctrl+F5). Select **Live App Designer** in Windows Setup to install Qt WebEngine. The editor loads it when the Designer opens. To add the preview to a source environment, run `python -m pip install -e ".[designer]"` with that environment's Python.

## Edit a running app

1. Use the app normally to reach a particular state. Toggle **Select element**, then click the control. The inspector shows its selector and how many elements match it.
2. Choose a property, enter a value and press Enter or **Apply**. Alt-drag a control to adjust its margins, or its offsets if it uses absolute/fixed positioning. **Reset property** removes a style override. **Undo** and **Redo** use the project history.
3. Choose **text**, **placeholder** or **title** for an authored element with a unique ID. Editing text updates the leading text node and preserves child elements such as icons. For generated controls, a stable ID, named form field or action identifies the content override across renders. Insert a widget inside an authored container or beside a leaf. Remove deletes an authored widget or hides a matching generated control. Undo restores it. Scoped style overrides also apply when the app renders a matching action again.
4. To describe a change to AI, select the point, enter a note and click **Pin note to selection**. Each of the 32 most recent notes carries a viewport position, element, preview generation and screenshot in the current Designer session.
5. Use the phone, compact, landscape or tablet preset to check layout. **Save project** persists the RML and style overrides. The preview uses temporary storage for the session. **Reload app** restarts its page, including initialization scripts. Closing the Designer discards its test data and notes.

A portable project's `.nen` file identifies the entry layout and the project-local sources used by the preview, HTML and Android builds.

```json
"portable_app": {
  "layout": "lifeplan",
  "language": "vi",
  "styles": ["src/style.css"],
  "scripts": ["src/model.js", "src/app.js"],
  "functions": {"lifeplanValidInterval": "src/valid-interval.js"},
  "icons": ["calendar", "plus"],
  "android": {"package": "vn.lifeplan.calendar", "versionName": "1.0.0", "versionCode": 1}
}
```

Each declared function file contains one JavaScript function expression. Call the named function at use time so edits reach existing event handlers. The watcher coalesces file changes for 45 ms and reads changed sources from disk. Reload app clears the preview cache. CSS, compatible authored content and named function edits keep the running page and its draft inputs. Syntax errors retain the last working function. Changing startup code, adding a function or restructuring the layout stages a new page automatically. The Designer preserves named form fields, focus and scroll, and swaps pages after the replacement loads and restores successfully. Passwords and file selections stay private. Apps can set `NodeEnginePreview.ready` to a promise and provide synchronous `capture()` and asynchronous `restore(data)` hooks for routes, modal dialogs and other app state. Keep captured state JSON-serializable. LifePlan uses these hooks to retain calendar navigation and drafts. A native Android Activity change requires a new APK.

## Inspect from AI

Enable **Edit → Settings → Plugins → NodeSCP** and copy the client command. Use `project.read` for the current revision, then `app.open`. `app.tree` lists visible controls with labels and selectors. `app.input` clicks a uniquely matched control or sets a field in play mode. `app.inspect` returns selection, pinned notes and current viewport. `app.capture` captures the page. `app.style` edits the same properties and uses the same undo history as the inspector. Mutating commands take a revision. A stale client should read the project again. [NodeSCP commands](nodescp.md)

## Game preview

In a native game, editing a frame graph or function body patches the running interpreter when its native hooks, saved-game bindings, continuations and stateful flow bindings remain compatible. Adding a stateless action to Update takes effect on the next frame. Frame number, entities and variable values survive the change. Changing scene structure or bindings can require restarting Play. Pause and choose **Inspect running scene** to pick a runtime entity. Use the gizmo and **Apply inspected transforms to scene** to save a staged transform as an undoable project edit. `scene.notes` gives AI the selected entity and point notes. Picking a named HUD element opens the Game HUD inspector. Edit label text or a layout property, undo the edit, or pin a point note. Compatible HUD updates retain the paused world frame and stable form controls. Exported games use their native build.

## Export and run

Open **Build → Build and run on device**. Choose **Build Android App APK** for a debug package, **Run App on Android Device…** to select an online ADB serial and install and launch it, **Export Signed App APK…** to supply a release key, or **Export App for Browser Device…** for standalone HTML. **Android device and emulator…** lists local AVDs and online devices. Start a headless AVD, select its serial, capture its screen, click or swipe the image, or enable the optional 1 FPS feed. Closing the panel stops screen capture. Android builds use SDK Platform 35, build-tools, platform-tools and a JDK. Set `ANDROID_HOME` and `JAVA_HOME` when using a separately installed toolchain. Build output shows the artifact path. Debug APKs use a local debug key. Updating an existing installation requires a compatible signature.

```powershell
python -m editor.app_build .\MyApp.nen --device emulator-5554
python -m editor.app_build .\MyApp.nen --release --keystore .\release.p12 --alias myapp
```

Portable APK builds reuse checked resources, Java classes and DEX in `generated/android-portable`. Each export links the current HTML and signs and verifies a fresh APK. For CLI signing, supply the keystore password through `NODEENGINE_SIGN_PASS` in the process environment. Omit `--device` to build without installing. NodeSCP exposes the connected devices in `device.list`, starts a debug build or device run through `app.build`, and reports completion and logs in `status`. An installed device plugin can call `window.register_device_target(label, callback)` in `start`. The callback receives the saved project path. Dispose the returned QAction with `deleteLater()` in `stop`. The plugin supplies the target-specific toolchain.

## Reusable components

The widget palette includes 11 offline icons, a saved preference and an editable saved list. The list uses IndexedDB transactions and supports confirmation, JSON backup and restore. Android uses the system document picker. Project icons are selected by name. The portable exporter adds the list implementation and Android backup bridge only to layouts that use them. The inspector runs inside the editor and is excluded from exported apps.

When you save a list item, the app checks the latest stored list in the same transaction. If the text already matches, it refreshes the view without writing the list again. A confirmed restore writes the entire validated backup directly. This replaces edits made in other windows before the restore. The list updates on screen after the transaction succeeds.

## Reproduce the LifePlan checks

Run from the NodeEngine checkout using its virtual environment. `verify_live_app` works on a temporary copy and reports median and p95 update latency for CSS, labels, functions and startup code. The active benchmark discovers calendar tabs and confirms each visible change. An incomplete run has an empty median and includes the transition counts. `bench_lifeplan` needs the `bench` extra. Supplying an APK clears **vn.lifeplan.calendar** on the specified test emulator. Use a dedicated AVD.

```powershell
$project = '..\LifePlan\LifePlan.nen'  # Set this to your separate LifePlan checkout.
python -m tools.verify_live_app $project .work\designer-test.json
python -m tools.bench_lifeplan $project .work\idle.json
python -m tools.bench_lifeplan $project .work\active.json --designer --exercise
python -m tools.bench_lifeplan $project .work\android.json --apk ..\LifePlan\dist\LifePlan-1.0.0.apk --serial emulator-5580
```
