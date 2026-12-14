# Editing mesh components

Select the entity to change, then choose **Scene → LOD and Collision Proxy… → Edit vertices, edges and faces…**.
Use a NodeEngine primitive, an untextured static mesh baked from a profile, terrain or solid, or a previous GLB copy.

- Choose **Vertex**, **Edge** or **Face**. Click a visible triangle to select its nearest in-frame vertex, nearest in-frame edge segment or the triangle itself. Edges include diagonals. Use **Fit** if the component lies outside the view.
- Drag with the left mouse button to move the selection parallel to the view. Right-drag to orbit, scroll to zoom and use **Fit** to frame the mesh.
- For exact edits, choose the component number and enter an XYZ offset in mesh-local units. Click **Move**. The displayed center tracks the selected component.
- For texture placement, enter **Scale U**, **Scale V**, the angle in degrees and **Shift U/V**. Click **Apply UV** to scale and rotate the whole surface about (0.5, 0.5), then shift it. A negative scale mirrors the corresponding axis. Each click builds on the previous edit. The editor generates box UVs for meshes with missing or constant coordinates.
- **UV grid** displays an eight-cell checker per texture tile with red and green axis stripes. Drag or orbit to inspect seams. The grid is a viewport aid. Save the GLB and use the entity material to see the final texture in Game Preview. [NodeSCP UV controls](nodescp-shapes.md#adjust-texture-placement)
- Use **Undo** and **Redo** for individual edits. **Cancel** discards the draft. **Save GLB copy** creates a content-addressed asset under `assets/procedural` and assigns it to the selected entity in one scene undo step. Other entities keep the original mesh.
- Use **Fit box collider** separately if a collision shape also needs changing.

The 3D viewport uses the optional Designer component (Qt WebEngine) and WebGL 2.
The numeric controls also work in the base editor. The mesh editor translates
existing components. Position edits keep indices, UVs, vertex colors and materials, move
coincident vertices together across seams, and recalculate normals around the
changed triangles. Matching normals stay smooth across UV seams, while distinct
normals preserve sharp edges. It rejects collapsed triangles. Check for self-intersections
when moving components across other faces.

Supported assets have one untransformed, indexed triangle primitive with embedded,
tightly packed buffers, up to 100,000 vertices and 200,000 triangles. Model
animations, skins, texture images and external buffer files require a static bake
first. To return to parametric profile controls, use the original glTF asset.
