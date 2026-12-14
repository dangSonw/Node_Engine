# Editor Settings and NodeSCP

Open **Edit → Settings…** (Ctrl+,) in the project editor. **General** controls layout restoration at startup, preview audio, 3D render scale and the thresholds used by Inspect Assets. **Apply** updates the editor immediately. **Cancel** discards pending changes. **Restore Defaults** stages the original settings, including disabling plugins, until you apply them.

## Connect an AI client

1. Open a project. Under **Settings → Plugins**, select **NodeSCP**, check **Enable this plugin**, then click **Apply**.
2. **Copy client command** copies a command for the editor's actual Python interpreter and current session. Run it to get the available methods, edit operations, templates and widgets. Close Settings before issuing edit commands.
3. From a source checkout, an agent can also run the following in PowerShell. The first command lists enabled editors and their current project paths.

~~~powershell
.\.venv\Scripts\python.exe -m editor.nodescp --list
.\.venv\Scripts\python.exe -m editor.nodescp SESSION project.read
.\.venv\Scripts\python.exe -m editor.nodescp SESSION nodes.search --params query.json
.\.venv\Scripts\python.exe -m editor.nodescp SESSION edit.preview --params edits.json
.\.venv\Scripts\python.exe -m editor.nodescp SESSION edit.apply --params edits.json
~~~

Use the session name returned by the first command. Pass a UTF-8 JSON object with **--params FILE**, or **--params -** for standard input. The client returns JSON and sets a nonzero exit code on error. Python clients can also import **call(session, method, params)** from **editor.nodescp**.

NodeSCP uses a user-local Qt named pipe on Windows and a local socket on Unix. Enabling the plugin gives processes under the same user account access to the open editor, including unsaved documents. Disabling it closes the endpoint and its clients. Each editor window gets a separate session name.

## Repeated edits and draft replays

Run `python -m editor.nodescp SESSION --stream` once. Send UTF-8 JSON objects on stdin, one per line. Read one flushed reply per line in order. The process keeps Qt loaded and uses a separate local socket for each request. Full requests use `{"method":"project.read","params":{"section":"graph"}}`.

On a starter graph with a current native preview build, send these lines individually. Inspect the replay result before sending the third line.

~~~json
{"method":"project.read"}
{"replay":180,"graph":"start>>sets(score=0,lives=3); rise=wave(time(),2); update>>pos('player',[0,rise,0])"}
{"apply":true}
{"preview":"rise.amplitude=.25"}
{"apply":true}
~~~

The replay runs a copy of the active main graph. It skips creating visual nodes, leaves the editor and undo stack untouched and returns the final native state. The regular **preview.replay** method accepts the same optional **graph** string alongside **revision**, **frames**, **input**, **ui** and **restart**. Both runs use the draft. The same expansion and validation limits apply as in a graph edit.

**apply** with the boolean value **true** submits only the immediately preceding successful shorthand preview or replay draft. The editor checks the revision again and commits one undo step. To send an edit directly, use `{"apply":"rise.speed=4"}`. Both **preview** and **apply** also accept operation arrays. The shorthand tracks revisions returned by **project.read**, **edit.apply** and **project.save**. After any error, read the project again. Closing stdin ends the client with status 1 if any request failed.

## Build a scene and test it in one request

With a fresh project open, send each line separately to the stream client.
Read the reply before deciding to apply the draft.

~~~json
"read"
{"replay":60,"draft":"vars(lives=3); mesh.sphere('ball',[0,2,0],material='#ef6633',body='dynamic'); camera.iso('eye'); hud.hearts('hp','lives',3); loaded()>>mount()","only":["frame","variables.lives"]}
{"apply":true}
"validate"
"save"
~~~

Use `draft` for a mixed edit string or JSON operation array. New assets go into a
private directory. The shared headless host can read unchanged files through
same-volume hard links. Read-only files, unsupported volumes and project-specific
hosts use copies. Draft writes require a new path. Saves have a separate root.
Use `graph` for graph-only drafts. Use one of these fields per replay. The
optional `only` array requests up to 64 dot-separated snapshot fields. Restart
applies the same selection to each result. Omit it to get the full snapshot.
An unsuccessful request clears the stream client's remembered revision and draft.

- `{"find":"THREE.MeshStandardMaterial"}`, `{"find":"RAPIER.World.castRay"}` and `{"find":"Blender.look"}` search native operations by familiar names. Read `references` for examples and units, `commands` for required and optional fields, positional arguments and fixed shortcut values, and `limits` for unsupported features. Some examples provide approximations. Use paginated `nodes.search` for concrete signatures and `nodes.catalog` with optional `workflow`, `category`, `query` and `variants:true` for families.
- `{"asset":"coin"}` finds up to four entries. Inspect the source with `assets.preview`, then import with `assets.use('coin','pack/title',place=false)`. Use `icon='@coin'` in a HUD command. [Library search and reimport](nodescp-assets.md)
- `{"inspect":"ball"}` returns the authored entity and world matrix. Static mesh and sprite bounds are in world units. For the hierarchy selection use `scene.inspect` with `select:true`. For an active game use `preview.snapshot` to read simulated state.
- After pausing Play, `{"views":["game",{"preset":"layers","focus":"ball"},"iso"]}` returns paths, image dimensions, the shared frame and `widgets.hud.elements.hp.bounds` as left, top, width and height in UI pixels. Presets include game, front, layers, side, top and iso. Supply yaw, pitch in degrees or distance for an orbit. A session retains the two latest view sets. Copy images needed for a report before the session ends.
- `vars(score=0,title='Harbor',ready=false)` declares a float, string and boolean. Use `vars(level={'type':'int','value':1})` for an integer. The graph expressions `get('level')` and `set('level',2)` infer its type. Explicit forms include `get('gold',type='int',scope='global')`. A repeated `var.score` shares a reader within a graph expression block. Existing nodes called `var` retain their original pin access.
- `node.mode('calc','Multiply')` changes an arithmetic node in place by ID. Matching inputs, compatible connections and a custom label survive. An incompatible connected port rejects the edit. Use `graph.prune()` in a preview to list unreferenced data nodes and repeated pure expressions. Generated IDs are eligible by default. `named=true` includes user-chosen IDs. Labels, embedded code, execution nodes, layout annotations and breakpoint targets protect nodes. Use `merge=false` to limit cleanup to unused expressions.

Use `graph.prune(inline=true)` to move eligible literal scalars and vectors directly into matching input fields. Check `unused`, `merged` and `inlined` in the preview. The editor's Clean Up Graph action requests all three.

### Test a control at two screen sizes

On a fresh scene, send one request after `"read"`. The first snapshot shows the phone layout. The restarted run uses a new viewport and the same private save root.

~~~json
{"replay":2,"viewport":[390,780],"draft":"vars(clicked=false); hud.button('go','Play')>>sets(clicked=true); loaded()>>mount()","ui":[{"frame":0,"tap":"go"}],"restart":{"frames":2,"viewport":[960,540],"ui":[{"frame":1,"tap":"go"}]},"only":["variables.clicked.value","ui.widgets.hud.elements.go.bounds"]}
~~~

In a mixed draft, put a control at the start of an action chain. A button or icon button generates an On Button Click event. An input or checkbox generates On UI Value Changed. The event targets the template ID as the runtime widget name. Mount each template once on scene load. For an independently named widget use an explicit `click(widget, element)` or `change(widget, element)` event. Use `hud.patch` for subsequent visual edits to an existing control. A new action chain adds another listener.

Use `viewport` with two integers in 1–16384 pixels to include UI bounds. Restart inherits it unless overridden. Both results should report `variables.clicked.value` as true. After applying the draft, use `{"preview":"hud.patch('go',text='Continue',width=160)"}` to change the caption and width. [HUD properties](ui.md#add-native-game-controls)

Scene commands use literal arguments. `describe.scene_text` lists shortcuts,
ordered arguments and reference terms. Scene transforms use degrees. Body
dimensions use half-extents or radii. `body.fixed`, `body.dynamic` and
`body.kinematic` configure an existing entity. `collider.add` can extend a
simple collider into a compound body. Use `collider.fit` for mesh dimensions.
For a ray, supply the origin and the entire displacement vector.

See [scene recipes](nodescp-scene.md), [geometry](nodescp-shapes.md),
[animation and audio](nodescp-motion.md), [native HUD](ui.md),
[portable recipes](creator-library.md) and [replay isolation](replay-worker.md).

## Reuse a short function

In a mixed edit or a Creator Library recipe, declare a function once and call
it by name. Each use creates one ordinary call node in the main graph. Open
the function to edit the underlying nodes. On a starter graph this example
sets the score to 12 and marks the player alive.

~~~python
vars(score=0,alive={'type':'bool','value':False})
def earn(v,k=2):
    bonus=v*2
    return bonus+k
def celebrate(v):
    set('score',earn(v))
    set('alive',True)
start>>celebrate(5)
~~~

Use a final return for a pure expression, or list action calls in order.
Use local assignments to name intermediate expressions. Inputs and the result
default to float. Write `def finished(n:float) -> bool: return n>=24` to
specify types. A new definition needs a distinct name. Use the returned
function ID in a subsequent edit to change its graph. The JSON form of a
definition is `{"op":"function.add","code":"def doubleValue(x): return x*2"}`.
NodeSCP parses this syntax into typed graph operations. The same operation
budget covers the definitions and the calls.

## Compact graph edits

With a widget named `hud` and an element named `panel`, use
`intro=update>>tween('hud','panel',phase(time(),0,.4,'once','out-quad'))`
to slide and fade it in over 400 ms. Change the entrance direction with
`intro.startoffset=[-48,0]`. The generated nodes are **Get Game Time**,
**Tween Phase**, and **Tween Widget**. A phase can also drive a sprite or
model with `update>>pos('player',mix3([0,0,0],[2,1,0],phase(time(),0,2,'ping-pong')))`.

Use the current revision from **project.read**. On a blank project these commands animate the player's Y coordinate with a sine wave. Preview reports four new node IDs and four connections. Apply commits the same changes as one Undo step.

~~~powershell
.\.venv\Scripts\python.exe -m editor.nodescp SESSION edit.preview --graph REVISION "rise=wave(time(),2); update>>pos('player',[0,rise,0])"
.\.venv\Scripts\python.exe -m editor.nodescp SESSION edit.apply --graph REVISION "rise=wave(time(),2); update>>pos('player',[0,rise,0])"
~~~

The server expands the text into editable nodes and wires. Breakpoints, stepping, save and export use the same graph as manual edits. Use the revision returned by Apply for the next edit. The following JSON changes the existing wave amplitude. Both **edit.preview** and **edit.apply** accept this form, including their optional **function** and **label** fields.

~~~json
{"revision":"NEW_REVISION","operations":"rise.amplitude=.5"}
~~~

| Task | Graph text |
|---|---|
| Initialize and increment a named variable | `start>>set('score',0); click('hud','add')>>set('score',get('score')+1)` |
| Show a panel and change a caption | `click('hud','more')>>show('panel')>>text('hud','msg','More')` |
| Branch on an event output | `press=click('hud','toggle'); gate=press>>branch(press.checked); gate.true>>show('panel'); gate.false>>show('panel',False)` |
| Animate a 2D sprite's displacement | `update>>ripple('river',[.01,0],[4,1],time()*2)` |
| Blend a 3D clip | `walk=start>>blend('actor','Walk',blend=.25)` |
| Edit a clip speed by ID | `walk.speed=1.4` |
| Share an action binding and a HUD button | `(press('retry'),click('hud','retry'))>>sets(score=0,lives=3)` |
| Combine Boolean pins | `ready=not (dead or won) and not paused` |
| Replace one data wire | `ref('move-1').value=[0,rise,0]` |

Define the **retry** action in the scene input map first. Each source in the tuple feeds the same execution input. **sets** writes numeric variables in order using normal Set Variable nodes. A name assigned to the chain identifies the last write. Boolean operators produce the engine's AND, OR and NOT nodes.

Each row assumes the referenced entities, assets, widgets and existing IDs are present and the execution output is available. Use **project.read** with `{"section":"graph"}` to inspect IDs. **start** and **update** are the existing IDs in a blank project. When an output already has a target, connect from the last action or explicitly edit its connections.

- Call a node by name without spaces, by its stable type number such as `n4140(time(),2)`, or by alias. **describe → graph_text** lists aliases. **nodes.search** accepts aliases and returns **call**, inputs and outputs. Use the numeric form for ambiguous names and project functions.
- Positional arguments follow the data input list. Named inputs ignore case, spaces and underscores. Omitted values use registry defaults. Use quoted strings, numbers, `True`, `False`, lists and dictionaries for literals. Vector inputs support expressions inside lists. Arithmetic and comparison operators expand to the corresponding numeric nodes, including `%` for the engine's signed remainder.
- Chain execution with `>>`. A bare node ID in a data argument selects its single data output. Specify a port for nodes with multiple outputs, such as `press.checked` or `gate.true`. Select an execution input explicitly with `source>>target.reset`.
- Assign a fresh ID with `name=call(...)` or `name=source>>call(...)`. The latter names the last action. Generated IDs and names appear in **elements** under the operation index. Use `ref('id-with-dashes')` for IDs outside identifier syntax.
- Assigning `id.input=value` replaces the wire or literal for that input. Former source nodes stay available. A duplicate node ID, invalid type or invalid execution path rejects the batch. Text is parsed as a restricted expression grammar. The editor executes the resulting graph during play.

Mix text and ordinary operations using **graph**. Each text block can contain at most 16,384 characters, separated into statements with semicolons or newlines. The batch limit of 512 operations includes the expanded edits. When a shared formula feeds several inputs it expands once per use in the intermediate representation. Split expressions larger than 65,536 expanded nodes into helper functions.

~~~json
{
  "revision":"REVISION",
  "operations":[
    {"op":"variable.set","name":"score","value":0},
    {"op":"graph","code":"award=start>>set('score',7)"}
  ]
}
~~~

## Author and run a game

On a **Blank 3D** project, read **project.read** to obtain its revision. Set **query.json** to **{"query":"Set Variable"}** to inspect the node's input names and types. The following **edits.json** adds a score variable and assigns it when the game starts. Replace **REVISION** with the value returned by the editor.

~~~json
{
  "revision": "REVISION",
  "label": "Set starting score",
  "operations": [
    {"op":"variable.set","name":"score","value":0.0},
    {"op":"node.add","id":"award","type":"Set Variable","values":{"Name":"score","Value":7.0},"position":[300,0]},
    {"op":"wire.connect","from":["start","Out"],"to":["award","In"]}
  ]
}
~~~

Run **edit.preview** to compile the proposed batch against the current project, including unsaved edits. It checks generated mesh paths and texture inputs in memory and preserves project files, the revision and Undo/Redo history. For the score example the result includes this **changes** object.

~~~json
{
  "nodes": {"added": ["award"], "updated": [], "removed": []},
  "variables": {"added": ["score"], "updated": [], "removed": []},
  "wires": {"added": [{"from": ["start", "Out"], "to": ["award", "In"]}], "removed": []}
}
~~~

The response includes **valid**, the input **revision**, **elements** and the net **changes**. An empty `{}` indicates a no-op. Only affected sections appear. **nodes**, **entities**, **variables**, **ui_assets** and **sprite_assets** list IDs or variable names. **wires** includes connections removed automatically with a node. **files.added** lists new primitive and profile meshes, edited GLB copies, animated models and their dependencies. **weather** reports the before and after settings. For a **function** batch, nodes and wires refer to that function. Generated IDs in **elements** are provisional. Supply **asset** on **sprite.add** to keep the same sprite ID across requests.

After reviewing the changes, send the same JSON to **edit.apply**. The editor validates the candidate again, commits the batch as one Undo entry and returns the new revision and final **elements**. Both methods reject stale revisions and invalid connections. Graph validation errors include node IDs. Save explicitly with **project.save** and the new revision.

Use **preview.play** with the new revision, then poll **status** until **ready** is true, **editing_scene** is false and **preview** is **running**. **preview.snapshot** returns native state, including variables, entities, logs and the frame number. This example returns **7** for **variables.score**. **preview.capture** returns the local BMP path and dimensions. Each capture replaces the previous frame, and disabling the plugin removes the temporary image.

For a reproducible test, call **preview.replay** with **{"revision":"REVISION","frames":15}**. Optional **input** and **ui** arrays use the engine's existing frame-indexed replay formats. The headless process uses the current unsaved graph, writes game saves in a temporary directory and returns the final native state. Valid frame counts are 1–10000. [Game input](input.md) · [UI replay](ui.md)

To check progress after a fresh launch, include **restart** in the same **preview.replay** request.

```json
{
  "revision": "REVISION",
  "frames": 80,
  "input": [{"frame": 1, "button": "Space", "down": true}],
  "restart": {"frames": 40}
}
```

The reply contains two snapshots under **result.first** and **result.restart**. Both launches use the same compiled graph and temporary save directory. The game graph handles saving and loading. The second launch starts at frame zero with its own optional **input** and **ui** arrays. The two runs together can use up to 10,000 frames. Each new request starts with empty storage. To test a one-time reward, reach an ending in each run and compare the coin balance and reward logs in the two snapshots.

## Adjust sky and fog

Use `{"op":"atmosphere.set","atmosphere":{"preset":"Day","fog":0.46,"cycle_seconds":0}}` in an edit batch to replace the atmosphere. **describe** lists presets and ranges. A cycle of zero holds the time of day fixed. Pass **null** as the atmosphere value to disable it. **edit.preview** reports the old and new settings under **changes.atmosphere**.

## Place primitives and sprites

Run **describe** for the operation fields, supported shapes and texture formats. A trailing `?` marks an optional field. In a **Cube Sandbox** project, send this batch to **edit.apply** with the current revision. The sandbox includes the PNG used for the sign.

~~~json
{
  "revision": "REVISION",
  "label": "Place a signpost",
  "operations": [
    {"op":"primitive.add","id":"post","shape":"Cylinder","segments":16,
     "position":[2,1,0],"scale":[0.2,2,0.2],"solid":true},
    {"op":"sprite.add","id":"sign","texture":"assets/models/grid.png",
     "asset":"grid_sign","position":[2,2,0.15],"width":1.5,"height":1,"sorting_order":1}
  ]
}
~~~

Both operations require a fresh entity **id**. Use **name**, **parent**, **position**, **rotation** in degrees and **scale** to place the entity. Each transform takes three numbers in XYZ order. Read **project.read** with `{"section":"scene"}` to find parent entities, material IDs and existing sprite assets.

- **primitive.add** accepts Box, Sphere, Cylinder, Cone, Capsule, Torus, Plane and Quad. Radial **segments** range from 3 to 128 and default to 32. Box, Plane and Quad use fixed geometry. Each scale component ranges from 0.01 to 10000. Set **material** to a scene material ID and **solid** to `true` for a static box collider.
- **sprite.add** creates a scene sprite asset and binds it to the entity. Use **project.read** with `{"section":"textures"}` to list PNG and JPEG paths under `assets/`. The edit checks the image and grid before committing. **asset** supplies a fresh sprite ID or the editor generates one. **width** and **height** default to one world unit, **pivot** to `[0.5,0.5]` and **filter** to `nearest`. Use `linear` for smooth filtering.

For a 2D atlas, choose a project image whose pixel dimensions divide evenly into the grid. This operation selects the third frame in the top row of a 4 × 2 sheet. Frames start at zero and advance left to right, then down.

~~~json
{"op":"sprite.add","id":"runner","texture":"assets/textures/runner.png",
 "columns":4,"rows":2,"frame":2,"flip_x":true,"pivot":[0.5,0],"position":[-1,0,0]}
~~~

In the signpost example, **elements["0"].mesh** returns the project-relative glTF path and **elements["1"].asset** returns `grid_sign`. Each result includes the entity **id**. Use **entity.put** to bind another entity to an existing sprite with `{"sprite":{"asset":"grid_sign","frame":0,"flip_x":false,"flip_y":false}}` in **properties**. A failed batch removes any meshes it created. Undo restores the scene and graph together and keeps reusable mesh files for Redo. Save with **project.save** and the revision returned by **edit.apply**.

## Create and edit profile meshes

Start with a **3d** or **sandbox** project. Use **edit.preview** and **edit.apply** with the same revision and operations. The editor and NodeSCP share the **Model from Profile** geometry generator.

~~~json
{
  "revision": "REVISION",
  "operations": [
    {"op":"profile.add","id":"beam","mode":"Extrude",
     "profile":[[-0.15,-0.1],[0.15,-0.1],[0.15,0.1],[-0.15,0.1]],"path":[[0,0,0],[0,2,0]]},
    {"op":"profile.add","id":"rail","mode":"Sweep","detail":8,"position":[-2,0,0],
     "profile":[[-0.1,0],[0,0.1],[0.1,0],[0,-0.1]],"path":[[0,0,0],[0,1,0],[1,2,0]]},
    {"op":"profile.add","id":"vase","mode":"Revolve","position":[2,0,0],
     "profile":[[0.3,0],[0.5,0.4],[0.2,1]],"detail":24}
  ]
}
~~~

- **Extrude** uses a simple 2D polygon and two distinct XYZ path endpoints. **Sweep** uses the polygon along a Catmull–Rom spline with at least two XYZ control points. **Revolve** takes at least two [radius, height] pairs about the Y axis with nonnegative radii and increasing heights. Omit the path for **Revolve**.
- Each point list supports up to 128 entries. Coordinates range from −10000 to 10000. **detail** is an integer from 3 to 64, default 16. **Sweep** and **Revolve** use it for subdivision. Supply the same transform fields and material ID as **primitive.add**. Use **entity.put** to configure a matching collider.
- Call **profile.read** with `{"id":"vase"}` to get the current revision, mesh path, mode, profile, path and detail. Send `{"op":"profile.set","id":"vase","detail":32}` in a new edit batch using that revision. Omitted geometry fields retain their values. Switching to **Revolve** drops the old path. Switching back requires a path.
- Each profile result reports the entity ID, relative **mesh** path, **vertices**, **triangles** and local **bounds**. Edits update only the specified entity. Identical recipes share a glTF file under `assets/procedural/`. The batch keeps up to 64 MiB of distinct generated profile data and writes only meshes referenced by the final scene. An existing file with different bytes at a generated path causes the transaction to fail.

## Move a vertex, edge or face

1. Use **mesh.read** with `{"id":"cube","kind":"Face","number":1}`. Choose **Vertex**, **Edge** or **Face** and the same one-based number shown in the [mesh editor](mesh-editing.md). The reply includes counts by kind, the selected vertex numbers, their local XYZ points, the center, the mesh path, a SHA-256 **source** fingerprint and the project **revision**. Coincident vertices across seams share one number.
2. Copy **revision** and **source** into **edit.preview**. This example moves the first triangle up by 0.125 units in mesh-local coordinates.

```json
{
  "revision":"REVISION",
  "operations":[
    {"op":"mesh.move","id":"cube","source":"SOURCE","kind":"Face","number":1,"offset":[0,0.125,0]}
  ]
}
```

3. Check the moved **points**, **center** and proposed **mesh** path in **elements["0"]**. Use **edit.apply** with the same request, then **project.save** with the new revision. The edit binds a content-addressed GLB under `assets/procedural/` to the selected entity. Other instances retain the source. Undo and Redo switch the binding.
4. Call **mesh.read** again before the next move. The editor numbers points by position, so moving a point can change its number. Use one move per entity per batch. Source models count toward a 64 MiB input budget per batch and distinct GLB copies share a 64 MiB output budget. The [mesh editor's static model limits](mesh-editing.md) apply.

## Inspect and edit GLB or glTF keyframes

1. Run **project.read** with `{"section":"scene"}`. Choose an entity with a GLB or glTF **mesh** under `assets/`. For an imported model without an instance, use **entity.put** to place it first.
2. Call **animation.read** with `{"id":"actor"}`. It returns the mesh path, editable node indices and local transforms, clip names and durations in seconds, the project **revision** and a **source** fingerprint covering the model and its dependencies. Use the exact returned names, including suffixes such as `Step (2)`.
3. Call **animation.read** with `{"id":"actor","clip":"Linear"}` to get the clip's **tracks**. For example, to raise node 1 by two units and return it to its starting position, copy **revision** and **source** from that response into this **edit.preview** request. Adjust the node and base translation to match the model.

~~~json
{
  "revision": "REVISION",
  "label": "Raise and lower actor",
  "operations": [
    {"op":"animation.set","id":"actor","source":"SOURCE","clip":"Linear",
     "tracks":[{"node":1,"path":"translation","interpolation":"LINEAR",
                "keys":[[0,1,0,0],[1,1,2,0],[2,1,0,0]]}]}
  ]
}
~~~

4. Check **changes.files.added** and **elements["0"]** for the proposed copy, clip duration and key count. Send the same request to **edit.apply** after review. If the project revision or source changes, read the model again and review the updated tracks. Verify the result with **animation.read**, then call **project.save** with the applied revision.

Each supplied track replaces all keys for its node and path. Omitted tracks retain their values. Use an empty **keys** array to remove a track, leaving at least one key in the clip. For a new clip, including on a static model, use **create** set to `true` and a unique **clip** name. Supply all changes for an entity in one **animation.set** operation.

- Translation and scale use `[seconds,x,y,z]`. Rotation uses a nonzero quaternion `[seconds,x,y,z,w]` that the editor normalizes. Times must be nonnegative and unique per track at float32 precision. The editor sorts keys by time.
- Editable tracks use dense float32 values with **LINEAR**, **STEP** or **CUBICSPLINE** interpolation. Omitted interpolation retains the previous mode and defaults to **LINEAR** for new tracks. The editor supports up to 16,384 keys per edited clip. NodeSCP allows up to 128 MiB per input including dependencies and 128 MiB of animated copies per batch.
- **CUBICSPLINE** requires at least two keys. Both **animation.read** and **animation.set** use flat rows with time, value, incoming slope and outgoing slope in that order. Translation and scale take 10 numbers per row. Rotation takes 13, with XYZW for each vector. Slopes are component rates per second. Only rotation values are normalized. Preserve the slopes returned by **animation.read** when changing a value, or use zero slopes for eased motion. The editor converts the rows to glTF triplets during save.
- Applying creates a fresh asset folder, copies the model and dependencies, and rebinds the edited entity. Other instances keep the original mesh. Undo restores the previous binding and retains the copy for Redo.

For example, this track moves up by one unit at second 1 and returns at second 2. Keep the other translation components at the desired base position.

~~~json
{"node":1,"path":"translation","interpolation":"CUBICSPLINE",
 "keys":[[0,1,0,0, 0,0,0, 0,2,0],
         [2,1,0,0, 0,-2,0, 0,0,0]]}
~~~

## Author a cutscene and a branching conversation

Call **chapter.read** with no parameters. The reply contains the active **scene_id**, **revision**, **cues**, **dialogue**, camera IDs, actor IDs with model paths, named sounds, project events and Boolean **conditions** with their initial values. Call **animation.read** with an actor ID to find its clip names. Use **describe.chapter** for the cue fields and dialogue limits.

The following batch works in a blank 3D scene. It opens a conversation and schedules a Dock event half a second after scene entry. Its handler logs the default greeting. The first button checks the current value of `ticket` at click time. The second button always leads to the village.

~~~json
{
  "revision": "REVISION",
  "operations": [
    {"op":"variable.set","name":"ticket","value":{"type":"bool","value":true}},
    {"op":"event.add","id":100120,"name":"Dock","parameters":[
      {"name":"Greeting","type":"string","default":"Welcome aboard"}
    ]},
    {"op":"node.add","id":"dock","type":"On Dock"},
    {"op":"node.add","id":"log","type":"Print Log"},
    {"op":"wire.connect","from":["dock","Out"],"to":["log","In"]},
    {"op":"wire.connect","from":["dock","Greeting"],"to":["log","Message"]},
    {"op":"cutscene.set","cues":[{"kind":"event","time":0.5,"event":100120}]},
    {"op":"dialogue.set","dialogue":{
      "version":1,"entry":"pier","output":"dialogue_line",
      "lines":[
        {"id":"pier","speaker":"Mira","text":"Which way?","choices":[
          {"label":"Board","condition":"ticket","target":"island","otherwise":"village"},
          {"label":"Stay","target":"village"}
        ]},
        {"id":"island","speaker":"Mira","text":"We made it.","choices":[]},
        {"id":"village","speaker":"","text":"The village falls quiet.","choices":[]}
      ]
    }}
  ]
}
~~~

**cutscene.set** and **dialogue.set** replace the corresponding scene document. For a partial edit, modify the array or object returned by **chapter.read** and send the complete updated value. Check **changes.events**, **changes.cutscene**, **changes.dialogue** and **changes.variables** in **edit.preview**. Call **edit.apply** with the same batch, then **project.save** with the returned revision. The editor records a single Undo entry.

Use **event.add** on the active scene's main graph before adding the handler or sender nodes. Choose an unused integer ID from 100000 through 199999 and a unique event name. The optional **parameters** array accepts up to 32 named typed ports with optional defaults. Omit it for an event without payload. A timeline cue broadcasts the defaults. To reuse an existing event, take its ID from **chapter.read** and inspect its parameters in **project.read** with **section** set to **graph**. After applying, the editor lists the event in **Scene → Cutscene Timeline… → Broadcast event**.

- **cutscene.set** accepts up to 255 cues in game seconds. Equal times execute in array order. A camera cut uses `{"kind":"camera","time":0,"camera":"intro"}`. An animation uses `{"kind":"animation","time":0,"entity":"actor","clip":"Wave","loop":true}`. The final actor binding can reference an **animation.set** copy created in the batch. Sound cues need a sound ID, voice name and loop flag. A **stop_sound** cue refers to a previously started voice. An **event** cue broadcasts a numeric project event ID. Set **cues** to `[]` to remove the timeline. [Cutscene Timeline](camera.md)
- **dialogue.set** accepts up to 64 lines with up to four choices each. Declare Boolean conditions before the dialogue operation. All lines must be reachable from **entry** and have a route to an ending. An empty **choices** array ends the branch. The editor reserves the scene or global string variable named by **output** for the current line ID. Set **dialogue** to `null` to remove the conversation and retain the variable for graph references. [Dialogue editor](dialogue.md)

## Set scene weather

Use `{"op":"weather.set","weather":{"kind":"storm","particles":8192,"intensity":0.6,"friction_multiplier":0.5}}` in an edit batch to replace the scene weather. Read **describe** for the available kinds and numeric controls. **intensity_variable** can reference a numeric scene variable created in that batch. Use `{"op":"weather.set","weather":null}` to disable weather. [Weather settings](weather.md)

## Author an app

- **project.create** takes **revision**, **folder**, **template** and an optional display **name**. It creates a new sibling folder next to the open project. Templates include **app2d**, **viewer**, **2d**, **3d** and **sandbox**. Save current edits before switching. Poll **status.project** for the returned manifest path.
- **project.read** lists layouts, functions, scenes and editor selection. Pass **{"section":"graph"}** or **{"section":"scene"}** for full documents. To inspect or edit an existing function, pass its numeric **function** ID to the graph read or edit batch. **scene.select** opens another saved scene.
- **ui.put** creates or updates a scene-owned RmlUi template by ID. **widget.add** takes its **template** ID and a palette **widget** name, and returns the inserted element ID under the operation's zero-based index in **elements**. Connect UI events to graph actions using the widget instance and element IDs. Use **preview.replay** with UI events to exercise a control and inspect the result.
- **project.validate** compiles the open project snapshot. **build.game** starts the editor's native build from that snapshot. Poll **status** for build output and **last_build**. The native toolchain requirements are the same as for **Build Game** in the editor.

## Protocol and plugins

Open one local socket per request. Send one newline-terminated UTF-8 JSON object, for example **{"version":1,"id":1,"method":"describe","params":{}}**. The reply uses the same version and ID and contains **result** or **error**. Requests are limited to 2 MiB, responses to 32 MiB and edit batches to 512 operations. App and game content stays in ordinary NodeEngine project documents.

The Plugins tab includes bundled plugins and installed Python packages that declare an entry point in **nodeengine.plugins**. The entry point resolves to a class with **start(window)** and **stop()**. An enabled plugin starts for each editor window and releases its resources on disable or window close. Packages run as local editor code and must be installed in the editor's own Python environment.

Use `scene.pick` with the revision and normalized x/y coordinates to pause and inspect a running game. Read the selection through `scene.notes`. For a HUD widget, pass its layout and element IDs, property, value and revision to `scene.hud.edit`. Portable layouts support `app.widget.insert` (selector, widget and optional project asset) and `app.widget.remove` (selector). Both take the current revision and participate in Undo.
