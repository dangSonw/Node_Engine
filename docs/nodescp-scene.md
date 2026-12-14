# NodeSCP scene authoring

Pass the block below as the `operations` string of `edit.preview`. Apply the same block with `edit.apply` and the same revision. The editor validates the candidate scene, writes referenced meshes on commit and groups the edits into one undo step. The equivalent JSON operations and optional fields are available from `describe`.

```python
camera.put("eye", [5, 3, 8], [0, 1, 0], fov=48)
material.put("ocean", "#267993")
material.put("lamp", "#ffd759", emission=[4, 1, .1])
material.put("stone", "#797581", roughness=.8, metallic=.15)
atmosphere.set({"preset":"Sunset", "fog":.15})
light.sun("sun", casts_shadow=true)
light.point("fire", "#e89645", 3, position=[0, 2, 0])
shadows.set(resolution=512, soft_filter=true)
post.set(exposure=.4, bloom=.35, fxaa=true)
water.put("bay", 30, material="ocean", reflection=.5)
surface.set("water", "ocean", params={"drift":[.03,.01,0]})
mesh.instances("rocks", shape="Sphere", segments=8, count=24, step=[0,0,0], jitter=[2,.1,1], seed=21, scale=[1.8,1,1.5], scale_range=[.7,1.3], yaw=[0,360], material="stone")
mesh.cylinder("tower", [0,1,0], [1,2,1], "stone")
mesh.sphere("light", [0,2.2,0], [.6,.6,.6], "lamp")
particles.put("embers", "Embers", entity="light")
```

## Rebuild Headland

[![Headland with a lit beacon, pine trees, a pier and gulls at sunset](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/headland.png)](https://cdn.jsdelivr.net/gh/dangSonw/Node_Engine@8618b75c4f8d5fc456810b3fe516e67f3c528bb0/docs/images/release-2.0.0/headland.png)

The [Headland recipe](../examples/headland.nodescp) builds the island, tower, beacon, pier and birds with 47 commands. The camera frames the tower. The lamp material glows, a point light illuminates nearby objects and the water reflects the scene.

1. Create a **Blank 3D** project and [enable NodeSCP](nodescp.md#connect-an-ai-client). Run `.\.venv\Scripts\python.exe -m editor.nodescp --list` from the repository root to identify its session.
2. In PowerShell at the same location, create a single JSON line for the preview. Copy the line printed by the last command.

```powershell
$headland = Get-Content -Raw -Encoding utf8 examples/headland.nodescp
@{ preview = $headland } | ConvertTo-Json -Compress
```

3. Run `.\.venv\Scripts\python.exe -m editor.nodescp SESSION --stream` with the session name from step 1. Enter `"read"` including the quotes. Paste the preview line. Inspect the response for the new camera, entities, materials and 14 generated mesh files.
4. Enter `{"apply":true}`, then `"validate"` and `"save"` on separate lines, checking each reply. The batch is a single undo step. Press **F5** for the game camera.
5. Try adjusting the `lamp` material's emission and the `key` light separately. Change `water.put` in a fresh copy of the recipe to experiment with wave amplitude and reflection strength.

## One command per object

Use `mesh.<shape>(id, position, scale, material)`. The 12 shapes are `box`, `sphere`, `cylinder`, `cone`, `capsule`, `torus`, `plane`, `quad`, `tetrahedron`, `octahedron`, `dodecahedron` and `icosahedron`. The last four have flat faces and circumradius .5 before scaling. Set a uniform scale to preserve a regular solid.

```python
camera.iso('eye')
mesh.box('floor',[0,-.1,0],[12,.2,12],'#31545c',body='fixed')
mesh.sphere('ball',[0,2,0],material='#ef6633',body='dynamic')
mesh.instances('gems',shape='Octahedron',count=7,position=[-3,1,-2],material='#ef6633')
```

An inline `#RRGGBB` color creates one reusable sRGB material per color. Inspect it in the material editor. A named asset allows independent roughness, emission and other settings. Supply `body='fixed'`, `'kinematic'` or `'dynamic'` on primitives and shape-based instances. Spheres and capsules get matching colliders. Other shapes get box proxies. The older `solid=true` option always creates a static box. Use [collider.fit](nodescp-shapes.md#snap-set-the-origin-and-fit-a-collider) for a static triangle collider.

## Terrain and props

```python
mesh.cone('tree',[20,0,0],[.35,1,.35],'#205549')
terrain.add('hill',12,1,'Alpine',steps=8,seed=42,solid=true,scatter='tree',count=10)
```

The extent and height use world units. Each of 2–192 grid steps per axis adds resolution. The mesh has `2 * steps²` triangles. Choose `Meadow`, `Alpine` or `Desert`. Supply `image='assets/hill.png'` to use heightmap lightness instead of seeded noise. `solid=true` builds the static mesh collider. `scatter` uses an existing mesh entity as the source and creates up to `count` editable children with varied yaw. The slope limit defaults to 30 degrees. Check the returned `placed` count on steep slopes. The source stays in the scene.

## Editing and reuse

- `material.put("lamp", emission=[2,.5,.1], bind=["light"])` updates a shared asset. Pass sRGB hex colors or linear RGB arrays. Metallic and roughness range from 0 to 1, emission from 0 to 1024 per channel. The first PBR field sets up material-local defaults of metallic 0, roughness .5 and black emission. Use the Material Asset dialog to adjust these settings or return to inherited shading. For translucent assets, specify `opacity` or `alpha_mode="blend"`.
- `light.put("key", "spot", "#ffdbb5", 2, direction=[0,-1,0], angle=25)` creates or updates a light by ID. Directional lights support shadows. The atmosphere drives the first directional light. Use `budget` to set the active light limit from 1 to 32.
- `camera.put("eye", preset="isometric", size=12)` activates the camera unless `active=false`. Presets are `perspective`, `orthographic`, `side`, `isometric`, `top` and `chase`. Camera positions and targets use parent space. The chase preset sets an initial view. Use graph logic to follow a moving object.
- `mesh.instances("posts", "tower", 12, position=[-6,0,0], step=[1,0,0])` creates editable entities `posts_1` through `posts_12` sharing the same mesh. Use either a source entity or a primitive `shape`. For explicit placement, supply `positions` in place of count, position and step. Optional `jitter` gives the maximum displacement per axis. Yaw is a range of added degrees, and scale range multiplies the three base scale components. The seed controls all three variations. Each call creates 1–4096 entities, subject to the 65536-entity scene limit. The renderer can batch compatible opaque draws. Source colliders and scripts stay on the source.
- `geometry.set("sail", [[0,0,0],[1,0,0],[0,2,0]], [0,1,2], double_sided=true)` stages an indexed glTF mesh. Supply flat zero-based triangle indices, up to 100000 vertices and 200000 triangles. Optional `colors`, `uv` and `normals` need one entry per vertex. Omitted normals are calculated from the faces. Geometry and water edits share the generated mesh budget of 64 MiB per batch.
- `particles.put("spark", "Sparks", position=[1,2,0])` creates an anchor. Use `entity` for an existing anchor. Presets include Sparks, Embers, Smoke, Steam and Falling petals. Use `kind="fog"`, `"decal"` or `"trail"` without a preset for other effects.

## Particle bursts and lifetime curves

For a one-shot spray on an existing object, set the rate to zero. An initial
burst also works with continuous emission. Modify the same ID to retune it.

```python
particles.put("spray", "Sparks", entity="light", burst=48, rate=0, seed=7, acceleration=[2,0,0], floor_y=0, bounce=.4, size_curve=[.2,1,.1], opacity_curve=[1,.9,0])
```

- `burst` emits 0–512 particles on the first rendered frame of an active anchor. Rendering a frame with the anchor inactive clears the pool. The next activation repeats the seeded burst.
- `acceleration` adds world-space X, Y and Z acceleration to gravity. Each component accepts −100 to 100 world units per second squared.
- `floor_y` constrains particle centers to a horizontal plane at that world height. `bounce` retains 0–1 of the impact speed on the first hit. The next hit stops vertical motion. Use `floor_y=null` to clear the plane and bounce.
- `size_curve` and `opacity_curve` contain 2–16 equally spaced multipliers over the lifetime. Values interpolate linearly. Size accepts 0–10 and opacity accepts 0–1. Pass `null` to restore the original growth or fade.

Use [Scene Effects](weather.md) to adjust a profile after applying it. These
particles are visual effects. Game collision events use physics bodies.

### Animated particle sheets and radial fields

```python
particles.put("leaves", position=[0,3,0], sheet="assets/leaves.png", grid=[4,2], fps=12, field=[2,1,0,5,6])
particles.put("leaves", fps=null, field=[2,1,0,5,-6])
```

- Pass a sprite asset ID for `sheet` to use its existing grid. Passing a PNG or JPEG under `assets/` creates or reuses a sprite asset without placing a separate sprite in the scene. The image must divide evenly into `grid=[columns,rows]` (default 1×1).
- Each billboard plays cells from the top left across each row, beginning at birth. Leave `fps` empty to play once over the lifetime, or loop at a positive rate up to 240 frames/s. The renderer multiplies texture color and alpha by the emitter tint and opacity. Use `color=[1,1,1]` to keep the original colors when applying a preset. Set `sheet=null` to restore soft circles and clear the loop rate.
- `field=[x,y,z,radius,strength]` attracts particles toward a world-space point for positive strength and repels them for negative strength. Acceleration falls linearly to zero at the radius. Strength ranges from −100 to 100 world units/s². The field advances in substeps of at most 1/120 s, capped at 0.25 s per render. Use `field=null` for the original analytical trajectory.

## Water and surface graphs

Each scene supports one wave surface and one surface graph. Target the graph by material to restrict its effect. Edit the same water ID to retain its mesh when the extent stays the same.

- `water.put("bay", mode="FFT", ripple_detail=.7, foam=.05, reflection={"mirror_divisor":2,"refresh_hz":30})` uses FFT waves. The default mode is Gerstner. Ripple detail ranges from 0 to 2. For buoyancy, pass distinct existing dynamic body IDs in `bodies`.
- `surface.set("water", "ocean")` uses moving procedural noise. Adding `detail_sprite` selects a distorted reflection texture from a single-frame sprite. The native renderer applies reflections, depth and foam over the graph pigment.
- `surface.set(params={"deep":[.01,.06,.11],"shallows":[.04,.28,.24]})` adjusts only the named nodes. Read the returned `params` to find parameter IDs. Supply a complete version 1 graph with `graph=` or select the `base`, `fog` or `water` preset. Use `surface.set("none")` to remove the graph.

## Physics and rigid assemblies

Build a moving cart with a fixed handle and lamp. The last command bakes the three colliders into one native compound body on the cart. The children keep their visual meshes, transforms and IDs. Send the block as one draft to undo the assembly in a single step.

```python
mesh.box("cart", [0,5,0], [2,2,2])
body.dynamic("cart", "box", mass=3)
mesh.box("handle", [0,1,0], [.1,.1,2], parent="cart", rotation=[0,90,0])
body.dynamic("handle", "box", mass=1)
mesh.sphere("lamp", [0,0,1], [.4,.4,.4], parent="cart")
body.dynamic("lamp", "sphere", mass=.5)
body.weld("cart", ["handle","lamp"], surface="Wood")
```

- Weld direct children with enabled box, sphere or capsule bodies and matching sensor mode. The parent needs a uniform positive scale. Its layer, mask, motion, friction and restitution govern the assembly. A parent without a body starts as a dynamic compound containing just the selected child shapes. The limit is 256 parts including the parent's original collider.
- Child bodies are removed. Aim impulses and contact logic at the parent. To revise the baked offsets, undo the weld, edit the children and weld again. The runtime treats the assembly as one body throughout replay and checkpoint restore.
- Mass defaults to the sum of the original masses in kilograms. Supply `mass=2` or `density=25` to override it. Density in kg/m³ is also available on `body.put`, `body.dynamic`, `body.fixed` and `body.kinematic`. The editor multiplies density by the sum of the scaled primitive volumes in world space, counting overlaps in each part. Reapply density after changing scale or geometry. Mesh volume is unsupported.
- Use `body.put("cart", surface="Rubber", friction=.7)` to apply a physics preset and override one coefficient. Presets are Default, Ice, Wood and Rubber. For extra shapes without separate entities, `collider.add("cart","sphere",[0,1,0],radius=.15)` uses local coordinates and an optional quaternion in W, X, Y, Z order.

## Hinges and sliders

Add a pendulum and an elevator in one scene edit. Each joint connects two solid rigid bodies, at least one dynamic, with one joint per pair. The Inspector also exposes **Physics → Add Physics Joint…** and editing from either endpoint.

```python
entity.put('wall', {'position':[0,4,0]})
body.fixed('wall','box')
entity.put('pendulum', {'position':[1,4,0]})
body.dynamic('pendulum','box')
entity.put('lift', {'position':[3,2,0]})
body.dynamic('lift','box')
joint.hinge('pivot','wall','pendulum',[0,4,0],[0,0,1],[-45,45])
joint.slider('rail','wall','lift',[0,1,0],[-.75,.75])
```

- The hinge takes an anchor, axis and limits in degrees. Use a Z axis for rotation in the XY plane. The slider takes an axis and travel limits in world units, followed by an optional anchor. Anchors and axes use world space. The second body's initial position is the default anchor. Limits must include zero, the initial pose.
- Both commands accept `collide=True` to allow collisions between the connected bodies and `friction` for the maximum resisting torque (N·m) or force (N). Reusing an ID replaces the full joint. Use `joint.remove('rail')` to release the slider. Removing a body removes its joints.
- Inspect `physics.joints.pivot.angle`, `physics.joints.rail.translation` and each joint's `enabled` flag in the runtime snapshot.

## Layered sprites

Use a root perspective camera looking down −Z. Each layer covers the chosen viewport aspect while preserving the authored sprite width, height and pivot. Depth is measured from the camera. Move the camera laterally to see relative motion. Reapply the layer after changing the target aspect or field of view.

```python
camera.side('eye')
parallax.stack({'sky':[24,'assets/sky.png'],'near':[6,'assets/trees.png']},aspect=2,overscan=1.1)
```

Enter 1–128 layers as `id: [depth, sprite ID or texture path]`. A PNG or JPEG in the project creates a trilinear sprite with the image's aspect ratio. Repeated paths reuse that asset. A number alone uses the layer ID as the existing sprite ID, for example `parallax.stack({'sky':24,'near':6})` when those two sprite assets exist. Use `parallax.set` for an individual layer with its own offset or sorting order.

```python
camera.put("eye", preset="side")
sprite.add("sky", "assets/sky.png", width=16, height=9)
sprite.add("trees", "assets/trees.png", width=16, height=9)
parallax.set("sky", 18, aspect=1.77778, overscan=1.1, sorting_order=-2)
parallax.set("trees", 7, aspect=1.77778, overscan=1.2, sorting_order=-1)
```
