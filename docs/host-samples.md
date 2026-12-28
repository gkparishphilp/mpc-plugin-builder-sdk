# Samples from the host: a reference for web (wasm) hosts

A plugin on the MPC reads its sounds from its own `Content/` folder. A host that runs plugins as
WebAssembly (grovr) has no folder, but it has the user's audio: imports, recordings, chops. The
framework's `mpc::Plugin::loadSample` (see `host-contract.md`, "Samples from the host") is how such a
host hands a plugin that audio. This page is the host's half: two exports and a message. The exports were built into a copy of grovr's
wrapper with Sample Drums and driven from Node exactly as the worklet drives them; the worklet handler
below is that same sequence written as a message.

## The call

```cpp
// framework/mpc_plugin.h
virtual bool loadSample(int slot, const float* const* channels, int numChannels,
                        size_t numFrames, double sampleRate);   // default: return false
```

Planar audio, any rate (the plugin converts), `numFrames == 0` clears the slot. The plugin copies; the
host frees its buffer when the call returns. The plugin never saves the audio in its state: the host
owns it and hands it over again after a project loads, before or after the parameters, in any order.

What a slot means is the plugin's. **Sample Drums**: slots 0-15 are pads 1-16 (MIDI notes 36-51). Once
a host has handed over any audio, it plays the host's pads only: an empty pad is silent, nothing
repeats or slices, and its Kit knob reads "Host". Trims, chops and recordings are the host's to make;
to change a pad, send it again (pads already sounding keep playing).

**Chromatic Sample Player**: slots 0-127 are recordings, the slot being the MIDI note each was recorded at; slots 128-255
are loop points for root (slot - 128), sent as one channel of two values, start and end as fractions of the recording.
Its README has the details.

## The two exports (C++, in the wasm wrapper)

```cpp
#include <cstdlib>   // at top level, with the other hoisted std headers

// The host asks for a planar buffer of channels x frames floats and fills it through the module's
// memory (re-read memory.buffer AFTER this call: the allocation may have grown it).
float* mpc_sample_alloc(int frames, int channels) {
  if (frames <= 0 || channels < 1 || channels > 2) return nullptr;
  return (float*)std::malloc((size_t)frames * (size_t)channels * sizeof(float));
}
// Hands the buffer to a slot, frees it whatever happens, returns 1 if the plugin took it.
// To clear a slot: mpc_sample_load(h, slot, 0, 0, 0, 0).
int mpc_sample_load(int h, int slot, float* buf, int frames, int channels, float rate) {
  int ok = 0;
  if (h >= 0 && h < kSlots && g_slots[h].p) {
    const bool has = buf && frames > 0 && channels > 0;
    const float* ch[2] = { buf, (has && channels > 1) ? buf + frames : nullptr };
    ok = g_slots[h].p->loadSample(slot, ch, has ? (channels > 1 ? 2 : 1) : 0,
                                  has ? (size_t)frames : 0, (double)rate) ? 1 : 0;
  }
  std::free(buf);
  return ok;
}
```

Add both to `EXPORTED_FUNCTIONS` (`_mpc_sample_alloc,_mpc_sample_load`).

For Sample Drums in grovr's wrapper, also hoist `<cctype>`, `<cstdlib>`, `<memory>` and `<mutex>` above
the plugin namespaces, add its namespace and `mpc_new` case, and its `-I`. Do **not** hoist
`dsp/wav.h`: it declares a global `dsp` namespace that makes `dsp::` ambiguous in plugins that use
`mpc::dsp`. Sample Drums includes it only in builds that read folders.

## The worklet message

```js
// in port.onmessage, beside "set" / "program" / "midi":
} else if (d.type === "sample") {
  // { type: "sample", slot, rate, channels: [Float32Array, ...] }   channels: [] clears the slot
  const ch = Array.isArray(d.channels) ? d.channels.filter(c => c instanceof Float32Array) : [];
  const frames = ch.length ? ch[0].length : 0;
  let ok = 0;
  if (!frames) ok = this.ex.mpc_sample_load(this.h, d.slot | 0, 0, 0, 0, 0);
  else {
    const ptr = this.ex.mpc_sample_alloc(frames, Math.min(ch.length, 2));
    if (ptr) {
      const view = new Float32Array(this.mem.buffer, ptr, frames * Math.min(ch.length, 2));  // after alloc
      for (let c = 0; c < Math.min(ch.length, 2); c++) view.set(ch[c].subarray(0, frames), c * frames);
      ok = this.ex.mpc_sample_load(this.h, d.slot | 0, ptr, frames, Math.min(ch.length, 2), +d.rate || sampleRate);
    }
  }
  this.port.postMessage({ type: "sample", slot: d.slot | 0, ok: !!ok });
}
```

And from the page, an `AudioBuffer` (decoded, recorded or chopped) goes over as copies, transferred:

```js
const channels = [];
for (let c = 0; c < Math.min(buf.numberOfChannels, 2); c++) channels.push(buf.getChannelData(c).slice());
node.port.postMessage({ type: "sample", slot, rate: buf.sampleRate, channels },
                      channels.map(c => c.buffer));
```

## Things to know

- **The message runs on the audio thread**, between `process()` calls: the copy and the allocation
  happen there. A pad of a few seconds is nothing; a whole kit of long loops at once can cost a
  block. Send pads as separate messages rather than one giant one.
- **Memory grows on load, never on play.** That keeps grovr's rule that a `memory.grow` mid-render
  is a glitch. The ceiling is the wrapper's `MAXIMUM_MEMORY` per node (64 MB today): about 6 minutes
  of mono 44.1 kHz audio across one Sample Drums track, less the plugin's own ~4 MB. Sample Drums also
  cuts any one sound at 20 seconds.
- **Re-send after every project load.** The plugin's state holds parameters only.
- **Starter kits**: Sample Drums' WAVs are in `plugins/Sample Drums/Content/Kits/` (rendered from the
  other Groundswell drum plugins; MIT). A host can ship them as assets and hand them over like any
  other audio.

## Testing

- `plugins/Sample Drums/tests/host_samples_test.cpp`: the plugin side natively, including a thread
  that reloads pads while the audio plays.
- A host's own test should instantiate the built `mpc.wasm`, hand a pad a 44.1 kHz sine through the two
  exports, play the note at 48 kHz and measure 440 Hz off the output; then clear it and measure
  silence. That is how this page's code was checked.
