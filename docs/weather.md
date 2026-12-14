# Weather and particle effects

Open **Scene → Weather…** in a 3D project. Choose Drizzle, Rain, Storm,
Snow, Blizzard, Dust or Fog and press OK. Play the scene to see movement.
Choose Disabled to remove the weather settings. Undo and Redo operate on
the whole edit.

Storm can use **Lightning flashes**. This control starts off. Wind X and
Wind Z specify horizontal movement in world units per second. The same
gust envelope affects water and objects already configured for wind.
With the in-game settings panel enabled, Tab exposes intensity and the
storm lightning switch during play.

**Intensity multiplier** binds the effect to a numeric scene variable.
For example, create a float named `rainLevel`, select it here, and set
it from the graph. The product of intensity and the variable is clamped
to 0–1. At zero the scene uses its original lighting. Weather uses the
selected atmosphere. Without one, Day fades in from the original background
and keeps the authored lights. A visible environment probe retains its sky.

The following object belongs under `features.3d.weather`. The example
requires a numeric scene variable named `rainLevel`.

```json
{
  "kind": "storm",
  "intensity": 0.85,
  "intensity_variable": "rainLevel",
  "particles": 8192,
  "seed": 42,
  "wind_x": 9,
  "wind_z": 2,
  "surface": 1,
  "dry_seconds": 15,
  "zones": [
    {"min": [-8, -4], "max": [0, 4], "dry_seconds": 3, "surface": 0.5},
    {"min": [0, -4], "max": [8, 4], "dry_seconds": 60}
  ],
  "friction_multiplier": 0.6,
  "lightning": false
}
```

The particle limit defaults to 8,192 and accepts 0–32,768. Set it to
zero for sky and surface effects alone. Fog uses distance attenuation
and cloud layers. The other presets draw a repeating field of particles
around the camera in one instanced GPU draw. Stable world coordinates,
the seed and simulation time determine the positions. The depth buffer
hides particles behind visible opaque objects. Nearby geometry softens
their edges. Use a fixed seed and a [recorded replay](recording.md) to
compare changes from the same camera.

Surface effect adjusts wet shading, rain rings and snow coverage on
upward-facing surfaces. Rain and snow share a 512 × 512 depth tile with
the surface shader. The tile follows the camera and projects along the mean
fall direction across a 48-unit width. Opaque meshes shield the area below
them. Sprites, water, wind-deformed foliage, animated meshes and translucent
parts are excluded. The tile is reused while its projection, meshes and
transforms stay the same. Outside its footprint, the shader treats surfaces
as exposed.

**Drying time** (`dry_seconds`, 0–86,400) sets how long full exposure takes to
fade after rain or snow stops. The default 0 follows the graph immediately.
With 15 seconds configured, a storm at half strength dries in 7.5 seconds.
New precipitation raises the level immediately. Pausing the world stops
drying. Wet shading, ground friction and wet contact sounds use the level
at the surface or contact, where shelter also applies. Raindrop rings stop
with the rain.

**Surface zones** let parts of the scene dry at different rates. For Drizzle,
Rain, Storm, Snow or Blizzard, choose **Edit zones…** and **Add zone**.
Double-click a cell to edit it. Use **Move up** and **Move down** to set
priority where rectangles overlap. The first matching row wins. **Remove**
deletes the selected row. Confirm both dialogs to apply the edit in one
undo step.

The optional `zones` array accepts up to eight rectangles. Each has a
`min` and `max` pair in world [X, Z] coordinates from −1,000,000 to
1,000,000. On both axes the minimum is inclusive and the maximum exclusive.
The minimum must stay below the maximum at 32-bit floating-point precision.
Outside all rectangles, the scene settings apply.

All zones receive the same precipitation. Each zone requires its own
`dry_seconds` (0–86,400), which overrides the scene value even when that
value is zero. The optional `surface` factor (0–1) multiplies the scene's
surface strength. Leave it blank for 1 or set it to 0 to keep the zone dry.
In the example, the left strip has half strength and dries in three seconds
after full exposure. The right strip includes X = 0 and dries in one minute.
Save Game restores the scene level and each zone's level by row index for
the same scene.

**Exposed friction multiplier** (0–2, default 1) adjusts combined Jolt
friction at ground-like contacts. For a fully exposed storm, 0.6 keeps
60% of the [material pair's friction](physics.md). The preset wetness or
snow amount, graph intensity and surface strength blend this effect. The
default skips the extra physics query. A solid collider within 72 units
towards the sky shields a contact. Give a visible roof a matching collider
for gameplay. The simulation uses scene and graph values. The Tab panel
changes local rendering only.

For a local effect, choose **Scene → Scene Effects… → Add effect**,
select an attached entity and choose Sparks, Embers, Steam, Smoke or
Falling petals. Adjust tint, radius, rate, lifetime, speed, gravity,
opacity and seed. Each emitter has a pool of 512 particles and can
request up to 256 particles per second. A scene can have 32 effects,
including trails, fog volumes and decals.

Open **Motion and lifetime…** on an emitter to configure an initial burst,
world acceleration, a horizontal floor and a single bounce. Set the regular
emission rate to zero for a single spray. Enter comma-separated radius or
opacity multipliers at evenly spaced ages. For example, `0, 1, 0` peaks at
half the lifetime. Clear a curve to restore its default. The same controls
are available through [NodeSCP](nodescp-scene.md#particle-bursts-and-lifetime-curves).
