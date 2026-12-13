# NodeEngine 1.7.0

For the next source version, see [What's new in NodeEngine 1.8.2](release-1.8.2.md).

## Explore Willowmere

Willowmere is a playable alpine lakeshore and an editable example for the Windows editor. It combines 36 glTF models with a visual graph that follows the terrain and keeps the player on the shore. Walk with **WASD**, use **Shift + right-click** to toggle mouse look, and press **Tab** to compare the scene settings in the running game. [Screenshots](../README.md#willowmere) · [Project and controls](../examples/Willowmere/README.md)

## Landscape editing

- Paint vegetation on terrain with density, slope and elevation controls. Fit obstacle colliders to selected trees and rocks, draw a walkable area, and install the exploration controller in another project.
- Orbit an individual model in the Inspector or jump to its instance in the scene. Move the game camera and drag its field-of-view handle in the viewport.
- Remap the viewport mouse buttons, invert orbit axes and zoom toward the pointer in perspective or orthographic view.

## Lighting and performance

- Seven lighting presets cover dawn, day, sunset, night, fantasy, dark fantasy and mystic fog. Adjust fog density, wind, waves or the length of the day in the running game.
- Economy, Balanced and Natural Ultra change model detail, render scale, shadow resolution and reflection cost. Balanced reuses shadows and planar reflections between updates when the camera is still. Natural Ultra renders both every frame.
- The renderer culls geometry for the main camera, shadows and reflections, and selects prepared meshes by projected size. The stopped editor viewport redraws on change. Play and navigation have separate frame limits, and Windows preview runs without opening a console.
- In the recorded 1280 × 720 lakeshore test on Intel Iris Xe, with VSync and a 30 FPS cap, Balanced ran at 29.6 FPS and 35.8% median GPU 3D utilization. Natural Ultra reached 29.7 FPS at 85.3% in the same view. [Test conditions, results and remaining limits](../examples/Willowmere/ENGINE-REVIEW.md)

## Windows downloads

| File | Use |
| --- | --- |
| `NodeEngine-1.7.0-Windows-x64-Setup.exe` | Install the editor, native preview and editable examples. The installer is unsigned. |
| `Willowmere-Windows-x64.zip` | Extract the entire folder and run `Willowmere.exe` to explore without installing the editor. |
| `NodeEngine-1.7.0-native-deps.zip` | Extract at the root of the matching source checkout to rebuild native targets. |
| `SHA256SUMS.txt` | Check the three downloads with `Get-FileHash -Algorithm SHA256`. |
