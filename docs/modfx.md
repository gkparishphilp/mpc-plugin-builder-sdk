# The standard MODS, MATRIX and FX tabs

Every Groundswell synth ends with the same three tabs: the same controls, in the same places, doing the same thing. An
instrument gets them from `framework/mpc_modfx.h`, and spends its own pages on what makes it different.

| Tab | Row 1 | Row 2 | Row 3 |
| --- | --- | --- | --- |
| MODS | LFO 1: Shape, Rate, Mode, Fade | LFO 2: the same | Mod Envelope: Attack, Decay, Sustain, Release |
| MATRIX | Source 1-4 | Dest 1-4 | Amount 1-4 |
| FX | Chorus: amount, Rate, Depth, Type | Delay: amount, Time, Feedback, Tone | Reverb: amount, Size, Tone, Pre-delay |

That is 36 parameters, declared in one run with the same ids, names, ranges and order everywhere. The header comment of
`mpc_modfx.h` shows the code around them. The parts underneath are `framework/dsp/mod.h` (LFO, envelope, matrix) and
`framework/dsp/fx.h` (chorus, delay, reverb), and can be used alone.

## The lists

The shared entries come first, always in this order. Leave out what the instrument doesn't have, keep the order of the
rest, and put its own entries after them.

- **Sources:** Off, LFO 1, LFO 2, Mod Env, Filt Env, Amp Env, Velocity, Key, Random, Mod Wheel, Aftertouch, then its own.
- **Destinations:** Off, Pitch, Cutoff, Resonance, Level, Pan, Chorus, Delay, Reverb, LFO 1 Rate, LFO 2 Rate, then its own.

`ModFx` finds Chorus, Delay, Reverb and the two rates by name, so spell them exactly so. A saved project stores the
position in the list: once released, only add at the end.

## How it behaves

- **Rate** is one knob from 0 to 100: 0.02 to 30 Hz when free, 8 bars to 1/64 when synced. Programs set it with
  `lfoKnobForHz()` or `lfoKnobForBeats()`.
- **Mode:** Free and Sync share one LFO between all notes; Retrig and Sync Rtg give each note its own.
- **Pitch** (and any destination starting with "Pitch ") is curved: 10 % is 0.12 semitone, 50 % is 3, 100 % is 12.
  `modPitchPercent()` converts semitones for a program. The matrix gives every other destination as -1 to 1, and the
  instrument scales it.
- **Delay and Reverb become sends** when a slot points at them, so their tails ring on after the route closes.
- The effects and LFO rates are shared by all notes, so the newest note's matrix result moves them.
- An effect at 0 % with no route costs nothing.
- Effects that are part of the instrument's character (drive, lo-fi, tone) stay on its own pages.

## ui.json

The last three pages of a banks layout (`ui-banks.md`):

```json
{ "name": "MODS", "key": 2, "banks": [
  { "name": "LFO 1", "controls": ["LFO 1 Shape", "LFO 1 Rate", "LFO 1 Mode", "LFO 1 Fade"] },
  { "name": "LFO 2", "controls": ["LFO 2 Shape", "LFO 2 Rate", "LFO 2 Mode", "LFO 2 Fade"] },
  { "name": "Mod Envelope", "controls": ["Mod Attack", "Mod Decay", "Mod Sustain", "Mod Release"] } ] },
{ "name": "MATRIX", "key": 2, "banks": [
  { "name": "Source", "controls": ["Source 1", "Source 2", "Source 3", "Source 4"] },
  { "name": "Destination", "controls": ["Dest 1", "Dest 2", "Dest 3", "Dest 4"] },
  { "name": "Amount", "controls": [
    { "param": "Amount 1", "polarity": "bipolar" }, { "param": "Amount 2", "polarity": "bipolar" },
    { "param": "Amount 3", "polarity": "bipolar" }, { "param": "Amount 4", "polarity": "bipolar" } ] } ] },
{ "name": "FX", "key": 2, "banks": [
  { "name": "Chorus", "controls": ["Chorus", "Chorus Rate", "Chorus Depth", "Chorus Type"] },
  { "name": "Delay", "controls": ["Delay", "Delay Time", "Delay Fdbk", "Delay Tone"] },
  { "name": "Reverb", "controls": ["Reverb", "Reverb Size", "Reverb Tone", "Pre-delay"] } ] }
```

Give all three `"key": 2`, whatever the number of pages before them: they are a group of their own on the second function
key, in the same place on every synth, and the instrument's own tabs fit without scrolling.

Pass `formatValue()` on to `ModFx::formatValue()`, or the rates and times show as bare numbers.
