# A bank of built-in programs, written as text

`tools/bank.py` turns a text file with one line per sound into an instrument's built-in programs. It also plays every
program, measures it, and sets its level. Use it when an instrument has more than a handful of programs and you don't want
MPC preset files (`.xpl`, see `docs/presets.md`; never ship both).

```
python3 tools/bank.py build  plugins/<Name>      bank.txt -> src/Bank.inc, then run tools/build.py
python3 tools/bank.py level  plugins/<Name>      set every program's output level in bank.txt, then build again
python3 tools/bank.py check  plugins/<Name>      play every program and measure it
python3 tools/bank.py demo   plugins/<Name>      play them all into build/bank-demo.wav, with a list of start times
python3 tools/bank.py import plugins/<Name>      print the plugin's present programs as bank.txt lines
```

The plugin needs a native build first, because the parameter ids, ranges and choices come from it. In the code,
`addPrograms()` holds one line:

```cpp
void addPrograms()
{
#include "Bank.inc"
}
```

## The file

```
# a comment
def m = engine harm timbre morph decay colour
def v = voices glide

Init | m=virtanalog 50 50 50 50 20

BASS Folded Growl | m=wavefold 75 60 40 28 20, v=1 40, modwheel>timbre=60
PAD Warm Swarm | m=swarm 18 55 70 72 20, lfo1=tri 0.3hz, lfo1>timbre=25, menv=900 1000 100 600, rev=35 75
```

- A line is a name, `|`, and what differs from the parameters' defaults, as `id=value`. A choice is written by its label,
  without regard to case or spaces.
- The first program is the starting point. Every other name begins with its category: `BASS LEAD KEYS PLUCK BELL CHORD PAD
  STRG VOX SEQ DRUM FX`. Programs are a flat list on the MPC, so this is what groups them. A name has at most 24 characters.
- `def name = id id id` makes a shorthand for several parameters in order. `-` skips one; a label with a space is written
  with `_` (`2_frames`).
- `same toms = ltom_tune mtom_tune htom_tune` makes a name that sets several parameters to one value.
- `tags ACID SUB 808 = BASS` adds categories of your own, and says which category's phrase they are played with.

With the standard MODS, MATRIX and FX tabs (`docs/modfx.md`) there are also:

| Written | Sets |
|---|---|
| `lfo1=sine 5hz f500` | Shape, rate and fade (ms). Shapes: `sine tri up down square sh smooth`. A rate is `0.3hz`, or a length from `8bars` to `1/64`, which also turns Sync on. `rtg` restarts it with each note |
| `menv=900 1000 100 600` | The mod envelope's A D S R |
| `lfo1>cutoff=30` | A matrix slot: source, destination, amount. Up to four |
| `lfo1>pitch=0.2st` | The same for pitch, in semitones. 12 is the most one slot can do |
| `cho= dly= rev=` | Amount rate depth type / amount time feedback tone / amount size tone pre-delay |

## Levels

`level` sets parameter 0, which has to be the output level in dB, so that the loudest half second of every program reaches the
same loudness (-14 dB, weighted roughly as the ear does), unless its peak would pass -1.5 dB first, or four
notes at full velocity would go more than 3 dB past full scale (into the plugin's limiter). Short plucks and drums
therefore stay quieter by this measure.

## Drum kits

`tags CLUB HIP DIRT = KIT` says that a program is a kit of the 16 standard pads (`docs/drum-pads.md`). It is then played as every
pad by itself and two bars of a beat. Its level is set by the average of the beat (-20 dB), with a kick, snare, hat and crash hit
together at full velocity staying within full scale, and the check names a pad that is far louder or quieter than the others. Use `= LOOP` for programs that play a sliced
loop: they are levelled alike, but their pads are not compared.

## What the check tells you

It plays a phrase that suits the category and flags programs that are silent, off the target level, clipping, still sounding
when they should have stopped, mostly off the note's harmonics, far heavier on the CPU than the rest, off centre (a DC
offset), or almost the same as another one. A flag is a question, not a verdict: a ring-modulated lead is meant to be off its
harmonics. **It can't tell you whether a sound is any good.** Listen to the demo for that.
