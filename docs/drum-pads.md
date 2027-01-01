# The standard drum pads

Every drum plugin answers the same 16 notes with the same drums, so a pattern moves from one kit to another, and a host can
write fills, ghost notes and grooves by role. The definition is `framework/mpc_drums.h`. Analog Drums, Digital Drums, FM Drums,
Sample Drums and Chip Drums follow it.

| Note | Pad | Role | Note | Pad | Role |
|---|---|---|---|---|---|
| 36 C1 | Kick | kick | 44 | Low Tom | tom |
| 37 | Snare | snare | 45 | Mid Tom | tom |
| 38 | Clap | clap | 46 | High Tom | tom |
| 39 | Rim | rim | 47 | Perc 1 | perc |
| 40 | Closed Hat | hat | 48 | Perc 2 | perc |
| 41 | Open Hat | hat | 49 | Perc 3 | perc |
| 42 | Crash | crash | 50 | Shaker | ride |
| 43 | Bell | bell | 51 | Kick 2 | kick |

Notes run in the MPC's pad order from the bottom left. This is not the General MIDI drum map: remap a GM file before playing it.

## The rules

1. **The same note does the same job in every kit.** The order is permanent: it is in every pattern anyone has written.
2. **Every pad makes a sound.** A kit without a drum plays a *stand-in* made from its nearest voice: that voice's current
   settings with the pitch, decay or noise moved, so it follows the voice's knobs.
3. **A stand-in sounds on its own.** Give each pad its own voice object, so a clap borrowed from the snare does not cut the
   snare off. The closed hat does cut the open hat.
4. **Every other note wraps onto the 16** (`mpc::drums::padOf(note)`), so any pad bank or octave plays the kit.
5. **The role is what a pad does in a groove**, not what it is made of. A shaker keeps time, so its role is `ride`. Only the
   two hats are `hat`: hosts use that role for the choke.
6. **A pad keeps its role when a kit gives it another name.** Perc 2 may be "Low Conga".

## In a plugin

```cpp
#include "mpc_drums.h"

const mpc::DrumPad kPadNames[mpc::drums::kNumPads] = {
    // what the kit calls it, the voice whose controls shape it (as its parameter names begin), the kit's own?
    {"Kick", "V1", true}, {"Snare", "V2", true}, {"Clap", "V2", false}, /* ... all 16, in order */
};
const mpc::DrumPad* drumPads() const override { return kPadNames; }

const int pad = mpc::drums::padOf(ev.note());     // in handleMidi: 0..15, an mpc::drums::Pad
```

`plugins/FM Drums/src/FmDrums.cpp` is the shortest example with stand-ins. A sampler returns the standard names: its pads are
its own, and its starter kits put each sound on the pad it belongs to.

## In a host

`Plugin::drumPads()` returns the 16 entries, or `nullptr` for anything that is not a drum kit. The note is `kFirstNote + i`, the
role `mpc::drums::kStandardPads[i].role`. For a web host, in the plugin's metadata JSON (hoist `mpc_drums.h` above the plugin
namespaces, with the other framework headers):

```cpp
if (const mpc::DrumPad* d = p->drumPads()) {
  j += ",\"drumPads\":[";
  for (int i = 0; i < mpc::drums::kNumPads; ++i) {
    if (i) j += ",";
    j += "{\"note\":" + std::to_string(mpc::drums::kFirstNote + i) + ",\"role\":\"" + mpc::drums::kStandardPads[i].role + "\"";
    j += ",\"pad\":\"";   j += mpc::drums::kStandardPads[i].name;
    j += "\",\"name\":\""; j += d[i].name;
    j += "\",\"voice\":\""; j += d[i].voice;
    j += "\",\"own\":"; j += d[i].own ? "true}" : "false}";
  }
  j += "]";
}
```

- Changing a track from one kit to another copies pad *i* to pad *i*. Nothing is lost, and going back restores the part.
- A fill or a generated groove should prefer pads with `own` true.
- A sliced loop in a sampler has 16 slices, not 16 drums: ignore the roles there.
