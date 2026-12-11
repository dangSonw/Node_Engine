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
.\.venv\Scripts\python.exe -m editor.nodescp SESSION edit.apply --params edits.json
~~~

Use the session name returned by the first command. Pass a UTF-8 JSON object with **--params FILE**, or **--params -** for standard input. The client returns JSON and sets a nonzero exit code on error. Python clients can also import **call(session, method, params)** from **editor.nodescp**.

NodeSCP uses a user-local Qt named pipe on Windows and a local socket on Unix. Enabling the plugin gives processes under the same user account access to the open editor, including unsaved documents. Disabling it closes the endpoint and its clients. Each editor window gets a separate session name.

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

The editor validates the candidate project before committing the batch as one Undo entry. **edit.apply** returns the new revision. A stale revision or an invalid connection leaves the edit unapplied. Graph validation errors include node IDs. Save explicitly with **project.save** and the new revision.

Use **preview.play** with the new revision, then poll **status** until **ready** is true, **editing_scene** is false and **preview** is **running**. **preview.snapshot** returns native state, including variables, entities, logs and the frame number. This example returns **7** for **variables.score**. **preview.capture** returns the local BMP path and dimensions. Each capture replaces the previous frame, and disabling the plugin removes the temporary image.

For a reproducible test, call **preview.replay** with **{"revision":"REVISION","frames":15}**. Optional **input** and **ui** arrays use the engine's existing frame-indexed replay formats. The headless process uses the current unsaved graph, writes game saves in a temporary directory and returns the final native state. Valid frame counts are 1–10000. [Game input](input.md) · [UI replay](ui.md)

## Author an app

- **project.create** takes **revision**, **folder**, **template** and an optional display **name**. It creates a new sibling folder next to the open project. Templates include **app2d**, **viewer**, **2d**, **3d** and **sandbox**. Save current edits before switching. Poll **status.project** for the returned manifest path.
- **project.read** lists layouts, functions, scenes and editor selection. Pass **{"section":"graph"}** or **{"section":"scene"}** for full documents. To inspect or edit an existing function, pass its numeric **function** ID to the graph read or edit batch. **scene.select** opens another saved scene.
- **ui.put** creates or updates a scene-owned RmlUi template by ID. **widget.add** takes its **template** ID and a palette **widget** name, and returns the inserted element ID under the operation's zero-based index in **elements**. Connect UI events to graph actions using the widget instance and element IDs. Use **preview.replay** with UI events to exercise a control and inspect the result.
- **project.validate** compiles the open project snapshot. **build.game** starts the editor's native build from that snapshot. Poll **status** for build output and **last_build**. The native toolchain requirements are the same as for **Build Game** in the editor.

## Protocol and plugins

Open one local socket per request. Send one newline-terminated UTF-8 JSON object, for example **{"version":1,"id":1,"method":"describe","params":{}}**. The reply uses the same version and ID and contains **result** or **error**. Requests are limited to 2 MiB, responses to 32 MiB and edit batches to 512 operations. App and game content stays in ordinary NodeEngine project documents.

The Plugins tab includes bundled plugins and installed Python packages that declare an entry point in **nodeengine.plugins**. The entry point resolves to a class with **start(window)** and **stop()**. An enabled plugin starts for each editor window and releases its resources on disable or window close. Packages run as local editor code and must be installed in the editor's own Python environment.

Use `scene.pick` with the revision and normalized x/y coordinates to pause and inspect a running game. Read the selection through `scene.notes`. For a HUD widget, pass its layout and element IDs, property, value and revision to `scene.hud.edit`. Portable layouts support `app.widget.insert` (selector, widget and optional project asset) and `app.widget.remove` (selector). Both take the current revision and participate in Undo.
