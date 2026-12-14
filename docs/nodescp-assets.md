# NodeSCP asset library

Use the local catalog to find artwork, sounds and animated models before writing a scene. On Windows the editor reads `D:/NodeEngine-Library/index/assets.csv` by default. On other systems it looks in `~/NodeEngine-Library`. Set `NODEENGINE_LIBRARY` to the library root before launching the editor to select a different location.

## Find and inspect

Enable NodeSCP and connect the [stream client](nodescp.md#repeated-edits-and-draft-replays). Send one request per line.

~~~json
{"method":"assets.search","params":{"kind":"3D","query":"character walk","limit":3}}
{"method":"assets.search","params":{"pack":"ui-pack-rpg-expansion","query":"barBlue","license":"CC0-1.0"}}
{"method":"assets.search","params":{"kind":"Audio","query":"card fan"}}
~~~

`assets.search` returns a total and a page of `assets`. Match all query words across path, pack, title, author, optional tags and catalog information. The optional kind, author, license and pack filters match entire fields, ignoring case. Kinds are `2D`, `3D` and `Audio`. Start at `offset` zero. The default limit is 12, with up to 100 results per request.

Pass the returned `source` file key, the short `key` or a unique `pack/title`. If a model and its cover image have the same name, use the file key. Each preview checks the catalog's byte count and SHA-256. The following examples use a local Kenney catalog.

~~~json
{"method":"assets.preview","params":{"source":"assets/Kenney/blocky-characters/Models/GLB format/character-a.glb"}}
{"method":"assets.preview","params":{"source":"ui-pack-rpg-expansion/barBlue_horizontalLeft"}}
{"method":"assets.preview","params":{"source":"casino-audio/card-fan-1"}}
~~~

- The preview includes the absolute local source path and a fingerprint. For audio, play the returned path locally. The catalog's `info` field can contain duration and sample rate.
- Images include width, height and a temporary PNG thumbnail up to 256 pixels per side.
- Models include triangles, clip names, durations, relative dependencies and a temporary offline HTML viewer. The viewer embeds external model resources. Open the returned `viewer` path in a WebGL browser while the editor is running.
- Use `fingerprint` on an import or reimport to pin the inspected bytes. Model fingerprints include the names and content of linked images and buffers. The editor refreshes its cached index when the CSV is replaced.

## Import a set in one Undo step

Read the active scene and check existing IDs. The example assumes the catalog entries above exist and the project has no conflicting IDs.

~~~json
{"method":"project.read","params":{"section":"scene"}}
{"preview":"assets.kit({'hero':'assets/Kenney/blocky-characters/Models/GLB format/character-a.glb','fill':'ui-pack-rpg-expansion/barBlue_horizontalLeft','deal':'casino-audio/card-fan-1'})"}
~~~

Review `changes.files.added` and the per-operation `elements` object keyed by index. For a kit, inspect each ID under that index, for example `elements["0"]["hero"].clips`. Preview validates the batch in isolation. Send `{"apply":true}` immediately after a satisfactory preview, then call `project.validate` and `project.save` with the revision returned by Apply.

`assets.kit(items, pack?)` maps each new ID to a source, short key or object containing `source` and any other `assets.import` fields except `id`. Include the preview's `fingerprint` in that object to pin a member. Supply `pack` to prefix every source with the same pack name and slash. This example uses titles from one pack and overrides the middle sprite's label.

~~~python
assets.kit({'start':'barBlue_horizontalLeft','fill':{'source':'barBlue_horizontalBlue','name':'Fill'},'end':'barBlue_horizontalRight'},'ui-pack-rpg-expansion')
~~~

The equivalent JSON operation uses `{"op":"assets.kit","items":{"deal":"casino-audio/card-fan-1"}}`. An invalid member rejects the whole batch. The limit of 512 library IDs per edit includes all kits, individual imports and reimports.

Use `assets.use` for a shorter import in a scene command. A HUD can reference a previously imported image by `@id` in the same edit. This alternate batch places a sprite and displays the same image beside a counter.

~~~json
{"preview":"assets.use('token','ui-pack-rpg-expansion/barBlue_horizontalLeft',position=[0,1,0])\nhud.counter('points',7,icon='@token')"}
~~~

- **3D** creates an entity with the supplied ID. Its mesh references the copied GLB or glTF and its local dependencies. Clips are part of that model. Use `animation.read` on the new entity to inspect them.
- **2D** registers a PNG or JPEG sprite. A HUD can use the returned project-relative `path` as its image source. Set `place` to true or supply a transform to create a sprite entity with the same ID. Optional sprite settings are `columns`, `rows`, `width`, `height`, `pivot` and `filter`. An atlas must divide the image dimensions exactly.
- **Audio** registers a WAV, Ogg, MP3 or FLAC sound by ID. Preview the resulting game to confirm native playback.
- **Transforms** use XYZ triples for position, rotation in degrees and scale. The optional parent refers to a scene entity. Use `name` for a human-readable label. IDs consist of 1–48 ASCII letters, digits, underscores or hyphens.

## Update an imported source

~~~json
{"preview":[{"op":"assets.reimport","id":"hero"},{"op":"assets.reimport","id":"fill","source":"ui-pack-rpg-expansion/barRed_horizontalLeft"}]}
~~~

Omit `source` to look up the original catalog path, or choose a replacement of the same kind. Rebuild the catalog after changing its source files. An import records the source key, pack, author, URL, license, hash, fingerprint and project path under the active scene's `library_assets`. A reimport preserves IDs, transforms and sprite settings. It updates the registered model entity, sound or sprite and matching HUD image references in that scene. Other scenes and independent copies retain their own bindings. If the bound entity or registration was edited to use a different file, choose a fresh ID.

Use one operation per library ID per batch. An individual catalog entry can be up to 64 MiB. The combined limit is 128 MiB, including model dependencies. Files live in versioned folders under `assets/library/`. A failed commit rolls back new files. Successful edits retain earlier versions on disk to support Undo and Redo. Check the asset inventory before export, since retained versions can increase build size. A saved project can play on a machine without the catalog. Reimport requires the corresponding catalog.

The index is UTF-8 CSV with headers `kind,pack,title,info,file,author,source,license,sha256,bytes`. The CSV `file` holds the relative library path and the CSV `source` holds the credit URL. The protocol names these fields `source` and `url` respectively.
