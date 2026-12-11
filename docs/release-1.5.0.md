# NodeEngine 1.5.0

## Portable apps

- Open a running app in Live App Designer, select a control and edit its text, layout or style. Compatible edits preserve the current screen and form inputs. Pin a screenshot note to a control to describe a change.
- Share project styles, scripts, named functions and offline icons across the Designer, HTML and Android exports. Saved-list widgets support JSON backup and restore using the Android document picker.
- Build a debug APK, select a connected Android device or emulator, or export a signed release APK with your own key. The device panel can start a local AVD, capture the screen and send touch input. [Designer and Android guide](live-app.md)

## Games and editor

- Patch compatible graph and HUD edits during native preview. Inspect a paused HUD, edit a label and undo the change. Embedded C++ changes require a rebuild. [Game preview](live-app.md#game-preview)
- Configure the editor and manage plugins in Settings. Enable NodeSCP to let a local client inspect an open project, submit validated edits, run previews and query their state. [Settings and protocol](nodescp.md)
- The Windows installer offers the Designer and native C++ tools as separate components. The native build resolves CMake and Ninja from the configured toolchain. [Installation and supported targets](getting-started.md)

## Windows release files

| File | Purpose |
|---|---|
| `NodeEngine-1.5.0-Windows-x64-Setup.exe` | Install the Windows editor and shared native preview. |
| `NodeEngine-1.5.0-native-deps.zip` | Restore native dependencies when building this version from source. |
| `SHA256SUMS.txt` | Verify both downloads with `Get-FileHash -Algorithm SHA256`. |
