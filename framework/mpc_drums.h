// mpc_drums.h - the standard drum pads: which note is which drum, the same in every drum plugin.
//
// SPDX-License-Identifier: MIT
//
// Sixteen pads from MIDI note 36 (C1), in the MPC's pad order; every other note wraps onto them. A pattern written for one
// kit then plays the right drums on any other, and a host can write fills and grooves by role. docs/drum-pads.md has the
// rules. In short:
//
//   1. The same note does the same job in every kit.
//   2. Every pad makes a sound. A kit without that drum plays a stand-in made from its nearest voice.
//   3. drumPads() says what each pad is called, which controls shape it, and whether it is the kit's own or a stand-in.
//
// THE ORDER IS PERMANENT: it is in every pattern anyone has written.
#ifndef MPC_DRUMS_H
#define MPC_DRUMS_H

#include "mpc_plugin.h"

namespace mpc {
namespace drums {

enum Pad
{
    padKick = 0, padSnare, padClap, padRim,
    padClosedHat, padOpenHat, padCrash, padBell,
    padLowTom, padMidTom, padHighTom, padPerc1,
    padPerc2, padPerc3, padShaker, padKick2,
    kNumPads
};

constexpr int kFirstNote = 36;

// What a pad does in a groove, not what it is made of. A shaker keeps time, so its role is "ride"; only the two hats
// are "hat", because a closed hat cuts an open one off.
struct PadInfo { const char* name; const char* role; };
constexpr PadInfo kStandardPads[kNumPads] = {
    {"Kick", "kick"},      {"Snare", "snare"},   {"Clap", "clap"},     {"Rim", "rim"},
    {"Closed Hat", "hat"}, {"Open Hat", "hat"},  {"Crash", "crash"},   {"Bell", "bell"},
    {"Low Tom", "tom"},    {"Mid Tom", "tom"},   {"High Tom", "tom"},  {"Perc 1", "perc"},
    {"Perc 2", "perc"},    {"Perc 3", "perc"},   {"Shaker", "ride"},   {"Kick 2", "kick"},
};

inline int padOf(int note) { return (((note - kFirstNote) % kNumPads) + kNumPads) % kNumPads; }

} // namespace drums
} // namespace mpc

#endif
