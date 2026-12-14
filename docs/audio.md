# Sounds and independent playback voices

The editor's **Scene > Sounds…** dialog imports WAV, Ogg, MP3 and FLAC files into
`assets/audio`, and supports naming/removing library entries. Choose the imported
asset through a **Play Sound** node's Inspector. Library and graph changes share
Undo/Redo and project save/reopen. Preview validates encoded audio; unsupported or
corrupt files report an error while preserving the previous running scene.

Each playback has a scene-wide **Voice** name, such as `music` or `pickup`.
Playing the same voice again replaces/restarts it. Different voices can share one
sound asset and have independent position, volume, loop and pause state.
The node's Loop setting repeats the whole sound; embedded file loop points are
ignored so they cannot silently override one-shot playback or its duration.

## Preview a media file

Select a sound in **Scene > Sounds…** or an audio or video entry in **Creator Library** and click **Preview…**. Play, pause, mute or drag the timeline to seek. Video clips with embedded subtitles offer a track selector. The preview reads codec information and shows author, license and source when the current scene links the file to a catalog entry.

The desktop preview requires Qt Multimedia from a matching PySide6 Addons installation. It decodes the waveform for clips up to 20 minutes into a fixed-size image. Click or drag on the waveform to seek. Longer clips retain the playback controls. Verify game sound in Play mode using the runtime mixer.

### Time captions against a clip

1. Open **Captions…** and choose **Open SRT…** or seek to the first spoken line and click **Cue here**. Replace the selected caption with the line. Each new cue starts at the playhead, lasts up to two seconds and ends within the clip. Adjust its start and end in the text editor. Ctrl+Z and Ctrl+Y undo and redo text edits.
2. Choose **Preview draft** to apply your edits. Thin marks on the waveform indicate cue starts. The track selector switches between the SRT draft, embedded tracks and subtitles off. Playback and seeking follow the player clock. A cue disappears at its end time.
3. Choose **Save copy…** and pick a new `.srt` filename. The editor writes a standalone UTF-8 file. Keep it with the source media for reuse and load it explicitly when reopening the preview.

Use numbered plain-text cues in chronological order with blank lines between cues. Each cue has a positive duration and may start at the previous end time. The draft supports up to 1 MiB, 4,096 cues and 4,096 characters per cue. Keep lines short for the three-line preview. Invalid edits leave the last valid preview in place.

```text
1
00:00:00,230 --> 00:00:02,620
Chuyến tàu đã đến.
```

## Contact sounds

Import clips under **Scene > Sounds…**, open **Contact sounds…** and add a
pair. Select two rigid-body surfaces or choose **Any** for either side. Manual
entries show friction and restitution for custom bodies in the scene. Choose a
dry clip, optionally a wet clip, minimum approach speed in world units per
second and volume. Confirm both dialogs to apply the library and rules as one
undoable change. Remove a clip from its rules before deleting the asset.

The first matching pair wins in either order. Put specific pairs above wildcard
rules. Matching uses the current body coefficients before the weather friction
adjustment. Jolt measures closing speed at the contact point before resolving
the impact. Sensors, tangential motion, sustained contacts and separations
produce no sound. An exposed hit in drizzle, rain or a storm uses the wet
clip while the impact point has positive surface wetness, including during
drying. [Weather zones](weather.md) use the same world X/Z contact point as
friction. A shelter along the precipitation path selects the dry clip even
with particles hidden. Snow affects friction and uses the dry clip.
The default weather friction multiplier of 1 also supports wet sounds.

The optional `features.gameplay.contact_sounds` array holds up to 32 rules.
This example plays a half-volume clip when wood hits the default surface.

```json
[
  {
    "first": [0.55, 0.25], "second": [0.5, 0.0],
    "dry": "wood_hit", "wet": "wood_splash",
    "min_speed": 1.0, "volume": 0.5
  }
]
```

Each surface is a friction/restitution pair or `null` for Any. Clip fields
refer to scene sound IDs. An empty wet ID reuses the dry clip. The mixer uses
one voice per rule (`contact_1`, `contact_2`, …) from the shared 256-voice
budget. Use distinct names for graph voices. Hits arriving while the rule's
voice plays or is paused are skipped, as are hits requiring a new voice when
the budget is full. The normal master gain, PCM capture and save replay apply.

## Nodes

Category 17 contains fourteen shared native definitions, IDs **17001–17014**.

| Node | Behavior |
|---|---|
| Play Sound | Start/restart a named voice with Sound, Loop and Volume |
| Stop Sound | Stop a known voice; its name remains available for queries/reuse |
| Pause / Resume Sound | Freeze/continue a voice's playback position |
| Is Sound Playing / Paused | Query state; an unknown valid name returns false |
| Set / Get Sound Volume | Per-voice linear gain between 0 and 1 |
| Get Sound Position | Current position in source seconds |
| Get Sound Duration | Registered asset duration in seconds |
| Sound Exists | Test the scene sound library for an asset ID |
| Stop All Sounds | Stop every voice, retaining named slots |
| Set / Get Master Volume | Linear gain applied to the complete mix, from 0 to 1 |

Control/getter nodes requiring a voice report an error for an unknown name.
Voice names require nonblank text with at most 128 UTF-8 bytes and no control
characters. Volume changes reject nonfinite/out-of-range values. Invalid Play
parameters are rejected before replacing the previous voice. Pausing/stopping
an already paused/stopped voice follows SDL_mixer's idempotent behavior.

## Native playback and reproducibility

All four executables use the same SDL_mixer code. The mixer produces 48 kHz
stereo float PCM at the end of each simulation step, after graph/event/timer
delivery. Fractional sample time carries into subsequent steps. Named voices
retain source positions and SDL_mixer handles resampling. Master gain is applied
to the mix, then final output is clamped to [-1, 1].

Interactive Preview and graphical games feed this PCM into an SDL audio device
stream. Editor Pause pauses both simulation and the output device; Resume
continues them. Stop/reload replaces the audio scene. A failed replacement keeps
the existing audio context and device. Queued output above 250 ms is cleared
after a device stall to bound latency; discarded device backlog does not rewind
the simulation. Audio is updated with the simulation, so a main-thread stall can
cause a gap. A device-free/headless run or graphical `--frames` replay generates
the same PCM without opening speakers.

`--audio-output path.wav` records IEEE float stereo WAV output. It is available
on both headless and graphical executables. `--project-root` resolves asset
paths for manual root builds; editor Build Game copies assets into the build
directory. For example:

```powershell
.\build\node_preview.exe --ir examples/audio_demo/generated/game.ir.json `
  --project-root examples/audio_demo --frames 42 `
  --input-replay examples/audio_demo/input-replay.json --audio-output audio.wav
```

The native snapshot preserves the asset definitions in `scene.audio_assets`
and exposes voice state/master volume under `audio`. Loading a scene starts
with no playing voices; this is not a running-game save/resume implementation.
Audio voices are scene-wide and have no entity activity or prefab ownership yet.

## Demo and evidence

Open `examples/audio_demo/project.json`. The generated music tone loops softly.
Space plays a short effect; P pauses music, R resumes, S stops every sound,
V lowers music volume, M mutes the master and L restarts/unmutes music.
Each action also changes the top-left sprite frame. The demo tones are generated
locally by `tools/create_audio_demo.py` and contain no third-party recordings.

`tests/test_audio.py` covers asset validation, actual editor authoring and all
fourteen native node functions. `tests/test_audio_runtime.py` measures PCM values,
voice replacement, sample timing, file rejection, native MP3 decoding and WAV
loop metadata with both one-shot and looping playback.
`tools/verify_audio_workflow.py` checks the actual editor/device path, failed
reload recovery, asynchronous Build Game and relocation. It compares state/WAV
bytes across headless and graphical Preview/export, with GPU comparisons for the
graphical pair. See [validation-report.md](validation-report.md) for results.

## Current boundaries

At most 1024 assets and 256 named voices per scene. Reuse voice names; stopped
slots are retained until scene reset. Files must resolve inside project assets,
with at most 64 MiB per encoded file and 256 MiB total. Accepted files must expose
a positive duration up to one hour, up to eight channels and 384 kHz. Encoded
files are cached in memory and decoded by SDL_mixer on demand. File loading is
synchronous. Captures are limited to 1 GiB; a single audio timestep is limited
to 60 seconds. Missing playback devices fail explicitly for interactive audio
projects; scenes without sound assets do not require an audio device.

WAV and MP3 are directly verified on Windows/WASAPI. Ogg and FLAC use the pinned
decoder but still need format-specific fixtures. These checks prove PCM and
device delivery; they do not certify acoustic output quality across hardware.
See [spatial stereo and occlusion](nodescp-motion.md#spatial-stereo-and-occlusion) for listener placement,
per-channel gain fades, physics masks and the spatial voice budget.
Pitch, general crossfades, buses, completion event nodes,
streaming, runtime file loading and device-change recovery remain pending.

## Runtime checkpoint groundwork

The internal version-2 `AudioCheckpoint` / `RestoreAudioCheckpoint` APIs rebuild
the mixer using an ordered journal of playback controls and exact mixing request
sizes. Repeated identical requests are run-length encoded. Elapsed sample totals
alone were insufficient: a combined-game test found different 44.1 kHz resampler
positions and future PCM when replay requests were split differently. Version 1
is rejected; this private format has no migration guarantee.

The state probe now passes 81 checks, including six fresh-process checkpoints,
389 continuation frames, 22.05/44.1/48/96 kHz WAV and MP3, and exact continuation
PCM. The combined-game probe passes 46 checks and seven matching capture pairs,
including capture continuation across a live context replacement. Invalid
records preserve the old mixer. See [persistence.md](persistence.md).

Recording is bounded to 65,536 journal entries, one hour of mixed output and
1,080,000 mixing calls; serialized history is limited to 16 MiB. Exceeding a
recording limit disables audio checkpoints until scene reset while playback
continues. Incoming records are checked before expensive replay. These are
defensive ceilings, not an acceptable restore-latency guarantee. Restore cost
still grows with history and active voice count; seekable converted assets or
another bounded-latency strategy are needed for unrestricted public game saves.

`TransferAudioOutput` hands the existing device and capture file to the prepared
candidate after staging succeeds, discarding queued pre-load output. The combined
probe passes with both the dummy driver and the machine's WASAPI output, checking
ownership, pause state and capture append. This verifies device delivery, not
acoustic quality. Host/editor/export integration remains unimplemented.
