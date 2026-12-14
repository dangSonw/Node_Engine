# Static geometry in NodeSCP

Send a snippet to `edit.preview`, then submit the same operations with the same revision to `edit.apply`. Each batch is one Undo step. Mesh inputs can come from an earlier command in the same batch, including a library import. Existing asset files stay available for Undo and Redo.

## Cut an opening

~~~python
mesh.box('wall',[0,1,0],[3,2,1])
mesh.box('door',[.05,.7,0],[1,1.6,2])
transform.snap('door',.25,'xz')
mesh.boolean('opening','wall','door','subtract',hide=true)
~~~

The two operands must be closed, consistently wound static solids. Choose `subtract` (default), `union` or `intersect`. The generated root entity uses the left operand's material binding. The mesh workshop bakes positions and normals in world space with a centered origin and zero UVs. Use a procedural or solid color material.

The result stores its operand IDs and operation in `boolean_recipe`. To adjust the cut after reopening the project, change an operand and rebuild the result.

~~~python
entity.put('door',{'position':[.25,.7,0]})
mesh.boolean('opening')
~~~

Rebuild requires the original result mesh and transform without a collider. For a transformed result use a fresh output ID. `hide=true` changes operand visibility only. Physics and scripts still run. `hide=false` leaves visibility as authored.

## Adjust texture placement

~~~python
mesh.quad('tile')
mesh.uv('tile',[2,1],90,[.25,.5])
~~~

`mesh.uv(id,scale,rotation,offset,pivot,source)` edits the primary UV stream on
a [static mesh](mesh-editing.md). Scale defaults to 1. Supply a scalar or a
nonzero pair. Negative values mirror the texture. Rotation uses degrees in
the UV plane. Both operations use the pivot [0.5,0.5] by default. Offset adds
UV units after rotation. Coordinates can exceed the unit square for tiling.
The result reports the GLB path and UV `min` and `max`.

The editor preserves split seam vertices. It generates box coordinates from
original positions and normals when the UV stream is missing or constant.
For an existing model, pass `source` from `mesh.read` to reject a stale edit.
Apply multiple transforms in one batch to publish the final referenced copy.
Undo restores the previous mesh binding.

## Snap, set the origin and fit a collider

~~~python
mesh.box('crate',[2.34,.5,-1.21])
transform.snap('crate',.5,'xz')
mesh.pivot('crate','base')
collider.fit('crate')
~~~

- `transform.snap(id,step,axes,origin)` rounds the world position to a grid, then converts back to local coordinates. The step is a positive scalar or XYZ triple. Defaults are 1, `'xyz'`, and [0,0,0]. In isometric scenes use `'xz'` for the ground plane. Halfway coordinates round to the nearest even grid index.
- `mesh.pivot(id,point)` accepts `'center'`, `'base'` or a local XYZ point. It offsets a new copy of the static mesh and compensates for the rotated, scaled transform to keep its world vertices in place. Use an ordinary leaf supported by the direct mesh editor, before adding a collider or children.
- `collider.fit(id,'box')` replaces the collider with the local bounding box. A displaced center uses a compound shape. `collider.fit(id,'mesh')` builds an exact static triangle collider from up to 100,000 vertices and 200,000 triangles. Mesh and compound bodies require a uniform positive scale. New bodies default to static. Existing character capsules are protected.

The batch budget for static mesh processing is 64 MiB of input files and 64 MiB of generated data. Repeated operations on the same inputs count each read. Inspect the result with `scene.inspect` or capture [native views](nodescp.md).
