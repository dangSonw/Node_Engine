# Animation and audio recipes

Send the following snippets as `operations` in [edit.preview or edit.apply](nodescp.md).
Each operation accepts named arguments and has a JSON form with the fields in `describe`.
Generated graph fragments use ordinary editable nodes. The result includes the expansion text and node IDs.

## Idle, walk and run

Use `animation.read` on an actor to discover clip names. For an actor named `hero` with clips Idle, Walk and Sprint, bind a speed variable in world units per second to the free Update output.

```python
vars(speed=0)
motion.drive('hero','speed','Idle','Walk','Sprint',walk_at=.1,run_at=4,blend=.18)
motion.notify('hero','Walk','Footstep',.24)
motion.states('hero',{'Jump':{'clip':'Jump','loop':false,'speed':1.1}})
```

The main graph uses absolute speed. Below `walk_at` it selects Idle, then Walk below `run_at`, then Run.
A reserved numeric variable tracks the last selection so playback advances between transitions.
Use `after='tick',port='Then'` to attach to a free execution output after speed has been written.
Each driver creates three scene-wide state names such as `hero.Run`. Change one with
`motion.states('hero',{'hero.Run':'SprintFast'})` or reuse it with `setanimationstate('other','hero.Run',.2)`
on a compatible model. Use a separate driver per actor. For one-shot states coordinate the return to locomotion explicitly.

Notify times use seconds. Native notifies match by clip across the scene. Scope the listener to one receiver as needed.
Both clip names and notify times are checked against the chosen model, including staged library imports.

## Contact and distance gain

For existing assets under the project root, register sound IDs with `audio.put`. Library imports already register IDs.

```python
audio.put('hit','assets/audio/hit.wav')
audio.put('splash','assets/audio/splash.ogg')
audio.contact('Rubber','Wood','hit','splash',min_speed=.3,volume=.6)
audio.contact('Any','Any','hit',volume=.3)
```

A surface accepts a physics preset, a rigid-body entity ID, a friction/restitution pair or Any.
Entity IDs copy their current surface coefficients. Repeating a pair in either order updates its rule.
Specific pairs are inserted before broader fallbacks. Native [contact playback](audio.md) suppresses overlaps on its per-rule voice.

For a continuous sound on an existing entity and a cooldown on an independent cue, start with a free Update output and an existing `wind` sound.

```python
loaded()>>sound('wind','breeze',True)
tick=update>>sequence()
audio.distance('breeze','tree','camera',1,25,after='tick',port='First',volume=.8)
audio.cue('hit','tick','ping',port='Then',cooldown=.5)
```

Distance applies smoothstep gain to a playing voice from the near level down to zero at far distance using world positions.
Stereo balance stays as recorded. Cooldown uses scaled game time and a reserved variable per voice.
For event-driven effects pass an existing event or branch node ID in place of `tick` and select a free output.

## Spatial stereo and occlusion

For a point source on an existing tree and a listener attached to the camera, bind the **voice ID** used by `sound`.

```python
audio.put('wind','assets/wind.wav')
audio.spatial('breeze','tree','camera',1,25,blocked_gain=.25,fade=.02)
audio.limit(8)
loaded()>>sound('wind','breeze',True)
```

The mixer folds the source to mono and pans it with equal power using the listener's world-space right vector.
The default `pan=1` gives full separation. Set `pan=0` for a centered source.
Distance gain follows smoothstep between `near=1` and `far=25` world units.
`fade=.02` sets the time in seconds for a full-scale gain change on each channel. Use zero for immediate changes.
These gains multiply the voice volume. Combining this route with `audio.distance` applies attenuation twice.

One physics ray from the listener to the source tests solid bodies on the selected layers
(`mask=4294967295` includes all). Sensors and both endpoints are ignored.
A hit multiplies gain by `blocked_gain=.25`. Use `mask=0` or `blocked_gain=1` to skip the query.
Inspect the voice's `spatial` object in the runtime output for its channel gains and `blocked` flag.

The scene budget defaults to 256 spatial voices. Starting a voice at capacity stops the oldest spatial voice.
Paused spatial voices count toward this budget. Ordinary music and UI voices have independent playback.
Edit the same voice ID to update its settings, or use `audio.unbind('breeze')` to restore ordinary playback.
Deleting either endpoint removes the binding. The route lives in scene data and needs no Update graph.
