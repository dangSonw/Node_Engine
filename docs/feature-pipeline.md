# Feature pipeline milestone

Scene documents may contain optional `features` metadata. The editor and export
validate the same JSON contract, and generated IR preserves it. The deterministic
headless helpers in `editor/core/feature_pipeline.py` cover tilemaps, sprite
states, sorting layers, runtime texture metadata, PBR materials, normal maps,
lights, acyclic Shader Graph data, animation transitions/notifies, two-bone IK,
cinematic camera interpolation, navigation, AI, streaming, replication,
inventory, combat, quests, autosave, profiling, plugins, watches, graph delete
and accessibility labels.

The native 3D renderer supports [weather and particle effects](weather.md).
Scene Lighting lists up to 1,024 authored lights. Set **Active light limit**
(`features.3d.light_budget`) to 1–32. Existing projects default to four.
The dialog identifies excluded lights. The mesh pass uses scene order,
skipping black lights and zero intensity. Lighting data is shared by
all draws in a view. More active lights add per-pixel work.
An active atmosphere uses the first directional light as its sun or
creates one, reserving the first slot. Shadow and spot cone indices use
the same selection.

The editor also provides a separate per-node code view. Action nodes may carry
an embedded C++ integration snippet; the dedicated C++ Code node provides an empty
body for authored code. Native Preview and Game share compiled hooks, stale hooks
trigger rebuilds, and compiler Problems navigate to the node/code line. Full
debugging, live code replacement without rebuild and script languages remain open.
Nominal Struct/Enum arrays/maps/sets now use the same editor and native workflow,
including node runtime-source inspection and editable action hooks; see
[typed-data.md](typed-data.md) for direct authoring and four-host evidence.

Tilemap meshes, sprite atlases, authored sprite state machines, declared runtime
texture files and the scene PBR normal-map resource now enter the SDL_GPU/resource
update path in the graphical host while metadata is preserved by the headless
host; state frame/time is serialized in native snapshots and can be changed by graph nodes.
Native navigation, AI state, combat, quest, interval autosave and inventory nodes
operate on runtime state. Replication is a local authority/value journal
without network transport. Profile samples use the game clock, not a CPU/GPU timer.
Metadata validation and Python helpers do not prove an implemented native backend.
Runtime texture replacement, Shader Graph authoring/render integration, network
transport and the full GUI debugger/IME gates remain open. The two templates under
`templates/games` are starter graphs with separate Python gameplay simulations;
complete native gameplay and interactive acceptance remain open.

## World streaming

Set `features.gameplay.world_streaming` in the scene to associate mesh entities
with cells. Use integer coordinates and entity IDs from the same scene.

```json
{
  "radius": 0,
  "cache_mib": 16,
  "prefetch_mib": 8,
  "upload_mib_per_frame": 4,
  "chunks": [[0, 0], [1, 0]],
  "entity_cells": {"tree": [0, 0], "rock": [1, 0]}
}
```

The initial center is `[0, 0]`. Pass the current cell to the **Center** input of
**Update World Streaming** as the player moves. The node returns the active
cells. The graphical host uploads glTF meshes, their textures and LOD variants
on the render thread. Shared models stay resident while any active
entity uses them. Entities omitted from `entity_cells` stay resident. Transforms
and collision bodies stay active across cell changes.

Optional `cache_mib` (0–512 MiB, default 0) keeps up to 128 recently retired
static models for backtracking. The oldest entries leave first. Animated
models and models larger than the budget leave as soon as they become
inactive. Loading a new scene clears the cache. The budget covers estimated
inactive model data only. Active models and pending GPU transfers use
additional memory.

Optional `prefetch_mib` (0–512 MiB, default 0) lets one background worker
decode models for the eight neighbors of each active cell. Each change queues
up to 128 unique paths, skipping active and GPU-cached models. Only static
models that fit the budget stay ready in CPU memory. The budget covers decoded
arrays. The worker charges shared pixels once and includes any encoded source
retained by a ready model after its pixels were released. Decoding a model
and matching encoded keys use temporary memory. Changing cells, replacing a
scene or restoring a checkpoint discards
pending work and prevents late results from entering the new batch.

With both budgets enabled, set `upload_mib_per_frame` (0–512 MiB, default 0)
to upload up to one decoded static model after drawing a frame. Work starts
only if less than half the target frame time has elapsed. The entire model,
including texture mip levels, must fit both this per-frame limit and the free
space in `cache_mib`. A completed upload frees its CPU budget for the
next model. Shared pixels stay charged until the last reference expires.
Previously cached models keep priority. The byte limit
controls speculative uploads. Upload time depends on the driver and hardware.

On entry the renderer uses resident, cached and staged models first. A decoded
model that exceeded the upload limit stays available for upload on entry.
The renderer loads remaining models synchronously, including any that failed
to decode in the background. Each prefetch batch and each synchronous
transition has its own table of exact PNG/JPEG matches, with up to 4 MiB of
temporary encoded keys and 4,096 entries per table. A rejected model resets
the worker's table. Models in the same batch can share a GPU texture even
when only some uploads fit before entry. A different format or mip count can
require another decode. The cache and upload budgets conservatively charge
each model's full size. A failed entry reports a node
error and keeps the previous cell set available for preview. A change of cells retires any
unused staged models. Spawning or cloning an entity in the current cell
can also consume a staged mesh. The two inactive sets share a limit of
128 models. When retiring an active mesh would exceed either limit, the
renderer discards speculative uploads first. If submission fails, the
renderer logs a warning and disables staging for that graphics device.

The `streaming` event reports active chunks, mesh paths, texture count and
synchronization time in `sync_ms`. Its `resource_bytes` estimate covers mesh
vertex and index data plus RGBA texture mip levels. `cached_mesh_bytes`
reports the estimate for retired meshes and `reused_meshes` counts cache hits during
that change of cells. `prefetch_requests` counts paths queued for the next
move. `prefetch_bytes` reports peak charged decoded storage for the previous
batch. `prefetch_hits` counts the models
used from that batch and `staged_hits` counts the subset already uploaded.
`sync_loads`, `sync_load_ms` and `sync_upload_ms` report synchronous loads
and host time spent loading and submitting uploads during the transition.

Pass `--trace-streaming` to a graphical game or preview to add
`unique_textures`, `decode_ms` and `gpu_mesh_bytes` to each `streaming` event.
These report distinct active model textures, cumulative background model
load time for completed static decodes, and estimated resident, cached and
staged mesh storage. The `textures` and `resource_bytes` fields count
each binding separately, including shared textures. Tracing also emits a
`stream_frame` event after each streamed frame. It records start-to-start
`interval_ms`, host work including staging in `host_ms`, and the staging
portion in `stage_ms`. Host timing separates swapchain acquisition
(`acquire_ms`), command submission (`submit_ms`) and other rendering work
(`encode_ms`). These intervals include driver waits. `stage_bytes` measures the estimate for the model
uploaded this frame. `staged_bytes` and `cached_mesh_bytes` share the GPU
cache budget. Tracing adds per-frame output, so leave it off during play.
