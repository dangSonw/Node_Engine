# Game UI templates and nodes

Game UI runs through the shared RmlUi service in native Preview and
generated games, both headless and on SDL GPU.

## Author a HUD

Open `examples/ui_demo/project.json` in the editor and press Play. **Add point**
increments the score/progress and rotates the Blockbench robot. The checkbox
enables the button, the slider updates `volume`, and Enter in the name field
updates the greeting. A/D moves the robot while gameplay has keyboard focus.

1. Use **Scene > UI Templates… > New HUD** to create a template. **Edit…** changes
   its name and RML markup; **Import RML…** reads an existing template. Templates
   are saved inside the scene and support Undo/Redo. Imported resource references
   must point to files already under the project's `assets/` directory.
2. For a HUD that follows the scene, connect **On Scene Loaded → Create Widget**.
   This event runs on entry and after each scene change or reload. **On Game Start**
   runs once per Play session. Give one event ownership of each widget instance
   to avoid creating it twice on first entry. Select the template in the Inspector
   and give its instance a unique Widget name, such as `hud`. [Scene lifecycle](scenes.md)
3. Address controls by their RML element IDs. Connect **On Button Click**, **On UI
   Value Changed** or **On UI Text Submitted** to ordinary game actions. Optional
   Widget/Element filters are constant IDs; an empty filter matches all IDs.
   Widget, Element, Value and Checked outputs belong to their own event handler.
4. Use **Build Game** to compile and stage the same UI, fonts, shaders, SDL image
   dependency and licenses. The generated game needs no Python or Qt runtime.

| Nodes | Behavior |
|---|---|
| Create Widget, Destroy Widget, Widget Exists, Show Widget | Named document instances and visibility |
| Set/Get Widget Text | Literal text, button captions and text-entry values |
| Set/Get Widget Value | Progress and slider values |
| Set/Get Widget Checked, Set/Get Widget Enabled | Checkbox and form-control state |
| Focus Widget Element | Keyboard focus by element ID |
| Set Widget Style, Set Widget Position, Set Widget Size | RCSS property and pixel layout changes |
| Tween Widget | Interpolate pixel offsets, XY scale, rotation in degrees and opacity with one Progress input |
| On Button Click, On UI Value Changed, On UI Text Submitted | Deferred graph event entry points |

UI consumes handled mouse/keyboard input before gameplay actions, including
clearing held game controls when UI takes over. Escape releases the embedded
viewport to the editor. Keyboard chords use each SDL event's modifier state, so
Ctrl+A and clipboard input remain valid even if the whole chord has been queued.
Pause freezes game/UI state; Stop discards instances, and Play recreates defaults.
Loading a replacement scene preflights its templates/resources before replacing
the live scene. Missing images or references outside `assets/` preserve the
existing scene and runtime process.

## Animate a widget and a scene together

Connect **Get Game Time → Tween Phase → Tween Widget** and run the widget action
from **On Update**. Create the widget on startup. Set **Delay** and **Duration**
in seconds, and choose **once**, **loop** or **ping-pong**. Duration is the time
for one leg. Curve and Controls follow **Ease Range**. For interactive scrubbing,
connect a slider value to Time.

Offset uses pixels relative to the laid-out position. The action owns the
element's RCSS transform and opacity. It rotates around the element's transform
origin. Easing can overshoot, with opacity clamped to 0–1. Use a nested element
to compose with an authored transform. Share the phase with **Vector Lerp**
and **Set Position** for sprites or 3D models. **Tween Transform** already
applies smoothstep internally, so choose a linear phase for that action.

## Native modules

- `runtime/src/ui_session.cpp` owns a RmlUi context per scene session. Concurrent
  sessions share the process-wide library/font lifetime, while document instances,
  element IDs, focus and event queues remain independent. A failed template load
  removes the candidate document and preserves existing instances.
- Templates are RML strings with a source URL for relative image/style resources.
  The host supplies its packaged font, registered as `node-ui`. SDL file I/O
  handles UTF-8 paths on Windows; the RmlUi stream drive separator is adapted
  consistently with its own file stream implementation.
- The service implements create/destroy/show/hide, literal Unicode text, progress,
  slider values, checkbox state, form-control enable/disable, CSS property changes
  and focus. Text setters escape RML and refuse to destroy child widgets.
- Button clicks, changes and text submission are copied into a bounded queue.
  Destroying or hiding an instance invalidates its pending events. Handlers are deliberately
  dispatched by the host after input processing, so game callbacks cannot destroy
  widgets inside RmlUi's event traversal. Programmatic changes follow RmlUi's
  change-event behavior. Enter and keypad Enter submit single-line text inputs.
  Dispatch shares the game instruction budget and reports the originating node.
  Recreating the same widget name cannot receive the destroyed instance's events;
  hidden or disabled controls cannot receive remaining queued callbacks.
- Both SDL input and deterministic context input are supported. The host supplies
  simulation time, pixel dimensions and density. The headless renderer decodes
  real image dimensions and uses the same FreeType layout and controls.
- Limits: 128 documents per session, 1 MiB RML and 4096 elements per document,
  64 KiB text setters/input, and 4096 queued events. Unknown names, invalid widget
  types and out-of-range progress/slider values are errors. RmlUi warnings/errors
  fail the current operation rather than producing a successful blank widget.

Use form controls (`input type="button"`), not a generic `button` tag, for disabled
button behavior. RmlUi has no browser default stylesheet: block containers need
`display:block`, and slider styling targets `slidertrack` / `sliderbar`.

## Color and GPU ownership

The stock SDL GPU backend writes sRGB CSS colors directly. On this engine's
`SDR_LINEAR` swapchain, `#4080c0` originally read back as `(137,188,225)`, instead
of `(64,128,192)`. `UiRenderer` now renders the UI into an RGBA8 UNORM layer,
preserving RmlUi's sRGB compositing. A fullscreen shader unpremultiplies the layer,
decodes sRGB, and premultiplies again before blending into the linear scene.
The SDR path keeps the original transfer function.

The backend source remains intact under `deps/`. `cmake/UiDependencies.cmake`
checks its two pinned source hashes and creates a build-directory adapter with
one optional explicit target format. Rendering commands, geometry, textures and
scissor handling otherwise use the upstream backend. Project-owned compositor
shaders are rebuilt with `tools/build_shaders.ps1`; precompiled SPIR-V is included.

Call `UiRenderer::begin`, `UiSession::render`, then `UiRenderer::end` after the 3D
render pass and before capture/presentation. Destroy sessions before their renderer,
and the renderer before its GPU device. Sessions are used on the runtime thread;
RmlUi globals are not a concurrent-thread API. Only SDR and SDR_LINEAR swapchains
are currently supported by the compositor. The renderer recreates its layer when
pixel dimensions change.

## Reproduce the evidence

```powershell
.venv/Scripts/python.exe tools/verify_ui_dependency.py
.venv/Scripts/python.exe tools/verify_ui_workflow.py --desktop
.venv/Scripts/python.exe -m pytest tests/test_ui.py tests/test_ui_runtime.py tests/test_runtime_build.py -q
```

The runner builds `tools/ui_probe`, packages its executable, SDL DLLs, shaders,
font and licenses into a fresh directory whose name contains Vietnamese characters,
then launches headless, SDR and SDR_LINEAR runs with a clean Windows-only PATH.
Each uses the actual `UiSession` implementation. SDL input is injected in GPU runs;
the test does not establish physical keyboard/IME behavior.

`artifacts/validation/ui-dependency-checks.json` records checks, source hashes,
pixel measurements and the isolated package path. Individual mode JSON/logs and
before/after/800x600 BMP captures sit alongside it; `ui-probe-linear.png` is the
inspected final screenshot. A new run clears the old success marker before build;
failure is persisted instead of leaving an earlier green report.

Dependency coverage includes controls and copied event payloads; enabled/hidden interaction;
literal text injection protection; failed-load rollback; independent concurrent
sessions; destroy/recreate and full library shutdown/reinitialization; Vietnamese
glyph coverage and Unicode resource paths. GPU pixel assertions cover CSS colors,
PNG sampling, UI/UI alpha blending, UI/scene alpha blending, preserved background,
scissor clipping, progress, visible slider geometry, text and resize anchors.

The workflow verifier opens the real editor, edits a template, checks Undo/Redo,
the template picker and save/reopen, and runs the embedded game. With `--desktop`,
click Add point and replace Player with `Đỗ Việt`, then press Enter when the ready
message appears. These are real OS input actions. Omitting the option skips only
this manual input gate. The rest checks Pause/Stop, failed-load rollback and an
asynchronous Build Game. It moves the source project away and launches all four
executables from a Vietnamese-named package with a Windows-only PATH. At four
and ten frames, states/events match exactly and Preview/export GPU BMPs are
byte-identical. See `artifacts/validation/ui-workflow-checks.json`,
`ui-desktop-state.json`, `ui-editor.png` and `ui-compiled.png`.

`--ui-replay path.json` supplies version-1 events (`move`, `button`, `text`, `key`,
`clear`) at zero-based frames. `examples/ui_demo/ui-replay.json` exercises clicks,
disabled behavior, checkbox, slider and Unicode submission on every native path.
The event `{"frame":0,"tap":"go"}` moves the pointer to the center of the
visible form control `go` on widget `hud`, checks the actual hit target and
presses and releases the primary button. Supply `"widget":"menu"` for a different
instance. An obscured, disabled or off-screen center causes a replay error.
Use `--viewport-size 390 780` with the headless host for a portrait layout and
control bounds in the snapshot. Physical input and IME require separate tests.

## Bind a native HUD to scene variables

In **Scene > UI Templates…**, edit the template and double-click a row in
**Structure**. **Properties…** edits the inline style and plain caption. An
element with an ID can also select compatible scene variables. For example,
`<progress id="health" ne-bind-value="hp" />` reads a numeric scene variable
named `hp`. The runtime clamps progress to 0–1.

Text accepts strings, numbers and booleans. Visibility, form control enablement
and checkbox state accept booleans. The compiler resolves these one-way bindings
from `ne-bind-text`, `ne-bind-visible`, `ne-bind-enabled`, `ne-bind-checked` and
`ne-bind-value`. The native UI applies them on creation and when the variable
changes during layout or frame updates. Use UI events to write user edits back
to scene variables. Browser previews use the authored defaults.

## Add native game controls

Choose **Scene > UI Templates… > Empty game HUD**, open **Edit…** and
double-click a control under **Native game HUD**. Select its panel in
**Structure** and open **Properties…** to edit it. NodeSCP creates the
same editable template. On a new scene, preview and apply this batch:

~~~python
variable.set('lives', 3)
variable.set('paused', 0)
hud.hearts('life', 'lives', 3)
hud.bar('health', 'lives', 3, segments=3)
hud.timer('clock', 75)
hud.counter('score', 4, label='Pts')
hud.iconButton('pause', 'pause', value='paused')
onsceneloaded() >> createwidget('hud','hud')
~~~

Give each control a unique ID. Reusing it replaces that control's generated
markup. To target a different template pass `template='status'`. Use the
control ID for button events or progress and `ne-hud-<id>` for **Tween Widget**
on the entire panel. Keep one **Create Widget** per instance on scene load.

| Control | Data and appearance |
|---|---|
| `hud.bar` | Numeric value or variable, normalized from `min` and `max` (default 0–1) and clamped. Set `segments` to 1–64 and `track` to the empty color. |
| `hud.hearts` | One filled icon per whole life, up to `max` (1–20). Customize `icon`, `emptyIcon` and `track`. |
| `hud.counter` | Integer readout truncated toward zero. Optional `label` and `icon`. |
| `hud.timer` | Seconds displayed as minutes and seconds, clamped to 00:00–5999:59. Bind an elapsed or remaining time variable for a live clock. |
| `hud.iconButton` | The `value` variable switches to `activeIcon` at 0.5. Built-in pairs are pause/play and sound/mute. Bind `enabled` to a boolean variable. |
| `hud.button` | Caption in `text`, optional scene variable in `bind`, boolean variable in `enabled`. |
| `hud.label` | Static text or a variable in `bind`. Set `align` to left, center or right. |
| `hud.input` | Initial `text` and `limit` of 1–4096 characters. Read user edits via Get Widget Text. |
| `hud.check` | Set `checked` to a boolean or the name of a boolean variable. Use a Change event to handle user edits. |

Use `hud.patch('health',segments=5,color='#ff8055')` to update specific
properties on a generated control. Set an optional property to `null` to
restore its default. `hud.remove('health')` removes that panel and its generated
style. Review event handlers referring to its ID. Label, input and button
font sizes accept 6–256 pixels.

Connect **On Button Click** with Widget `hud` and Element `pause` to your
pause action and update `paused` there. A sound button can similarly drive
the audio volume and update a muted flag. The bindings only read state.
For custom icons, supply a PNG or JPEG path under `assets/`. Use
`frame={'src':'assets/frame.png','width':64,'height':64,'border':8}`
to draw a nine-slice background using the source dimensions in pixels.

Use `anchor` with `top-left`, `top`, `top-right`, `left`, `center`, `right`,
`bottom-left`, `bottom` or `bottom-right`. Controls at the same anchor
stack when inserted unless you specify `y`. Positive edge offsets move inward.
The manual `safe` inset defaults to 16 pixels. Supply a number or a list
such as `[24,16,20,16]` in top, right, bottom, left order. Width accepts
pixels or a percentage such as `'28%'`. Set height in pixels, `color` and
`background` in #RRGGBB or #RRGGBBAA, and `visible` to a boolean variable.

## Show health, progress and an icon

Create a template with ID `hud` and instantiate it as `hud` on scene load.
The NodeSCP expression is `onsceneloaded()>>createwidget('hud','hud')`
when the scene has no existing load handler.
Use a project image with a path relative to the project root. Place the
following controls inside the RML body. The example expects a numeric scene
variable named `score` and an imported `assets/textures/pickup.png`.

~~~html
<img id="gold" src="assets/textures/pickup.png" style="width:38px; height:38px;" />
<span id="points" ne-bind-text="score">0</span>
<progress id="hp" value="1" />
<progress id="track" value="0" />
~~~

Put these rules in the head's style block. A progress control draws its
colored portion on the `fill` child. Give the empty track a distinct color.

~~~css
progress { display: block; width: 240px; height: 12px; background-color: #514457; }
#hp fill { background-color: #ff667b; }
#track fill { background-color: #ffcf56; }
~~~

With numeric variables `lives` (0–3) and `count` (0–24), send the fractions
to **Set Widget Value**. On a free Update output the NodeSCP expression is
`update>>value('hud','hp',get('lives')/3)>>value('hud','track',get('count')/24)`.
For other ranges, guard a zero maximum and clamp the fraction to 0–1.
If the scene already maintains a normalized variable, use `ne-bind-value`
instead of writing the same control from the graph. Check both the replay
values and a game camera capture with partially filled bars.

## Remaining work

Internal UI checkpoint groundwork is implemented and exercised across process
restart, including document/focus history, edited controls, scroll and queued
events. See [persistence.md](persistence.md#native-ui-checkpoints) for the 105-check
report, six matching GPU image pairs, rollback guarantees and limitations.
**Save Game** and **Load Game** expose whole-game checkpoints. Restoration
of transient caret, gesture and animation state still has limitations.

Dedicated image swapping and anchor/alignment/z-order nodes, two-way bindings,
navigation/gamepad, drag/drop, IME composition, accessibility,
localization, HDR and other platforms remain incomplete or unverified. Desktop
Unicode entry/clipboard and Enter were exercised on Windows; this does not
establish Vietnamese IME composition support.
