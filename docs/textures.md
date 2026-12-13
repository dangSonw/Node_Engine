# Static textures and material import

Open `examples/texture_demo/project.json`, then Play. The board is a reproducible
reference scene for the native renderer. Drag the center splitter to widen the
viewport when the fixed orthographic camera crops the outside columns.
Import Model accepts glTF/GLB and copies external images and buffers into Assets.
Build Game stages SDL3_image.dll together with SDL3.dll, shaders and nested assets.
The resulting game requires neither Python nor the original imported files.

Recreate the demo with `.venv/Scripts/python.exe tools/create_texture_demo.py`.
The board has ten panels, left to right:

| Row | Panels |
|---|---|
| Top | External PNG/opaque, data URI/mask, bufferView/blend over white, external JPEG, linear factor × vertex color |
| Bottom | Repeat, mirrored repeat, clamp, TEXCOORD_1 plus KHR_texture_transform, mipmap minification |

## Implemented

- PNG and JPEG in external relative URIs (including percent-encoded filenames),
  data URIs and bufferViews in glTF/GLB. Entities sharing a mesh share its GPU
  allocations. Normal maps use linear data, even when the same glTF image also
  supplies sRGB base color.
- Per-primitive baseColorFactor, baseColorTexture, COLOR_0 (VEC3/VEC4), arbitrary
  referenced TEXCOORD_n, and KHR_texture_transform scale/rotation/offset/channel.
  Missing UV channels, non-finite values and malformed textures fail explicitly.
- Nearest/linear magnification and minification, mip filter modes, repeat,
  mirrored repeat and clamp. Mipmaps are generated for materials that request them.
- OPAQUE ignores alpha; MASK discards below alphaCutoff; BLEND draws after opaque
  surfaces with depth testing, no depth writes and stable back-to-front primitive
  sorting. Alpha blends in linear space.
- Base-color images use sRGB GPU textures; vertex/factor colors are linear.
  The SDR_LINEAR swapchain encodes the final color as sRGB. For example a linear
  factor of 0.5 renders around byte 188, while a sampled byte 128 stays 128.
- KHR_materials_unlit disables the existing fixed directional face lighting.
  An absent material now uses the glTF default white instead of the old purple.
- Failed asset decode/upload preserves the previous live scene and GPU resources.
  A shared texture is released with its last owning mesh.

The renderer limits source vertices per primitive to one million and expanded
triangle vertices per model to three million. Each image is capped at 64 MiB
encoded/decoded and 8192 per axis; PNG/JPEG dimensions are checked before decoding.
The retained decoded images per model are capped at 256 MiB. Mipmaps and temporary
upload buffers add GPU memory beyond the decoded-pixel budget.

The loader streams the GLB binary chunk directly into the parser's buffer.
On hosts with at least four logical processors, foreground loads and world
prefetch share up to two decoder threads. They start on demand and handle
embedded images with at least 32 KiB encoded and at most 8 MiB decoded.
When both are busy, the loader decodes inline. External images and larger
surfaces also use the loading thread.

During a full scene load, models can reuse decoded pixels when their encoded
image bytes match. The temporary lookup table holds up to 4 MiB of keys and
4,096 entries. Images outside that budget follow the usual decode path. Each
model still checks its own decoded-pixel budget. Reloading builds a fresh table,
so editing an image in place takes effect even if its size and timestamp match.
Background prefetch and synchronous loads during a
[cell transition](feature-pipeline.md) each use a separate table with the
same limits on encoded keys and entries. The table keeps a weak reference to each
surface. Once the last mesh releases its pixels, the loader can still identify
a matching GPU texture by the original surface's ownership identity. A new
format or mip count can require decoding the retained source again. Staged
models and models uploaded on entry from the same prefetch batch share
matching GPU textures. Evicting the last owner releases the texture.

The renderer shares uploads for the same surface, GPU format and mip count.
For example, two materials can use different wrap modes on a shared texture.
Using one image for both base color and normals requires two GPU formats.

For sRGB surfaces that need neither locking nor color-key conversion, the
loader keeps RGB24 or RGBA32 rows until upload. Opaque RGB expands directly
into the RGBA transfer buffer. Prefetch accounts for the actual row pitch.
The image and model limits above still count four bytes per pixel. See the
[sprite budget](sprites.md) for shared atlases.

## Validation and limits

`tests/test_textures.py` measures actual Windows/Vulkan framebuffer pixels rather
than only comparing two implementations. `tools/verify_texture_workflow.py`
exercises the real file dialog, import, Undo/Redo, native embedding, failed reload,
save/reopen, editor Build Game and a relocated runtime package. Evidence is recorded
in `artifacts/validation/texture-*`; details are in validation-report.md.

Reusable assets, instance parameter nodes and Inspector authoring now build on
this renderer. See [materials](materials.md), [sprites](sprites.md) and
[animation](animation.md). Scene-feature PBR covers metallic/roughness, emissive
color, imported normal textures and directional/point lights. Runtime texture/UV
replacement, Shader Graph/SDL_shadercross, multi-light clustering and authored
normal-map UV transforms remain pending. Non-PBR meshes retain fixed face lighting.
All faces are rendered
without backface culling. Transparent primitives are sorted by their centers;
intersecting transparent triangles can still have ordering artifacts. These limits
apply equally to preview and export.

The color-space correction makes older flat-color models brighter. Existing
historical screenshot hashes are not expected to match the new renderer. Only
Windows/Vulkan and the SDR_LINEAR swapchain have been exercised on this host;
unsupported swapchain composition reports an SDL initialization error.
