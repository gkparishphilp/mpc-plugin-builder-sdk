// dsp/mod.h - the shared modulation parts of an instrument: LFO, modulation envelope, matrix.
//
// SPDX-License-Identifier: MIT
//
// mpc_modfx.h turns these into the standard MODS and MATRIX tabs; use that for a synth. Everything here runs once per
// control tick (8 to 24 samples) or per sample, whichever the instrument likes: the settings say how long a step is.
//
//   LFO rate   one 0..100 knob. Free-running it is 0.02..30 Hz, synced it steps through kLfoDivisions; right is faster.
//   LFO mode   Free: one LFO for the whole instrument. Retrig: each note has its own, from the start.
//              Sync: one LFO, locked to the song. Sync Rtg: each note has its own, at the song's tempo.

#ifndef MPC_DSP_MOD_H
#define MPC_DSP_MOD_H

#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#include "math.h"
#include "tempo.h"

namespace mpc {
namespace dsp {

// ----- LFO rate ------------------------------------------------------------------------------------
static const Division kLfoDivisions[] = {                       // slowest first; bars are 4/4
    {"8 Bars", 32.0f}, {"4 Bars", 16.0f}, {"2 Bars", 8.0f}, {"1 Bar", 4.0f}, {"1/2D", 3.0f}, {"1/2", 2.0f}, {"1/4D", 1.5f},
    {"1/2T", 1.33333333f}, {"1/4", 1.0f}, {"1/8D", 0.75f}, {"1/4T", 0.66666667f}, {"1/8", 0.5f}, {"1/16D", 0.375f},
    {"1/8T", 0.33333333f}, {"1/16", 0.25f}, {"1/16T", 0.16666667f}, {"1/32", 0.125f}, {"1/32T", 0.08333333f}, {"1/64", 0.0625f}
};
constexpr int kNumLfoDivisions = (int)(sizeof(kLfoDivisions) / sizeof(kLfoDivisions[0]));

inline float lfoRateHz(float knob) { return 0.02f * std::pow(1500.0f, clamp(knob * 0.01f, 0.0f, 1.0f)); }
inline int lfoRateDivision(float knob) { return (int)std::lround(clamp(knob * 0.01f, 0.0f, 1.0f) * (float)(kNumLfoDivisions - 1)); }
// The knob position for a rate, for built-in programs.
inline float lfoKnobForHz(float hz) { return clamp(100.0f * std::log(hz / 0.02f) / std::log(1500.0f), 0.0f, 100.0f); }
inline float lfoKnobForBeats(float beats)
{
    int best = 0;
    for (int i = 1; i < kNumLfoDivisions; ++i)
        if (std::fabs(std::log(kLfoDivisions[i].beats / beats)) < std::fabs(std::log(kLfoDivisions[best].beats / beats))) best = i;
    return 100.0f * (float)best / (float)(kNumLfoDivisions - 1);
}

// ----- LFO -----------------------------------------------------------------------------------------
// Positions in choice lists: permanent.
enum ModLfoShape { kLfoSine = 0, kLfoTriangle, kLfoSawUp, kLfoSawDown, kLfoSquare, kLfoSteps, kLfoSmooth, kNumLfoShapes };
enum ModLfoMode  { kLfoFree = 0, kLfoRetrig, kLfoSync, kLfoSyncRetrig };
inline std::vector<std::string> lfoShapeNames() { return {"Sine", "Triangle", "Saw Up", "Saw Down", "Square", "S&H", "Smooth Rnd"}; }
inline std::vector<std::string> lfoModeNames() { return {"Free", "Retrig", "Sync", "Sync Rtg"}; }
inline bool lfoIsSynced(int mode)  { return mode == kLfoSync || mode == kLfoSyncRetrig; }
inline bool lfoIsPerNote(int mode) { return mode == kLfoRetrig || mode == kLfoSyncRetrig; }

struct ModLfoSettings
{
    int shape = kLfoSine;
    bool perNote = false;
    float inc = 0.0f;           // cycles per step
    float edge = 1.0f;          // how much of a jump is taken per step: about 1 ms, so that squares do not click
    float fadeInc = 1.0f;       // per step; 1 = no fade
    float beats = 0.0f;         // synced: beats per cycle; otherwise 0
};

class ModLfo
{
public:
    float value = 0.0f;         // -1..1, the last output

    void reset(uint32_t seed) { seed_ = seed; phase_ = 0.0f; cycle_ = 0; value = 0.0f; }
    // A new note. `fresh`: the note was silent, so start on the wave; otherwise slide onto it.
    void restart(uint32_t seed, const ModLfoSettings& s, bool fresh)
    {
        seed_ = seed; phase_ = 0.0f; cycle_ = 0;
        if (fresh) value = wave(s.shape);
    }
    // Shared LFOs in Sync, once per block while the song plays.
    void lockTo(double ppq, float beats)
    {
        const double c = ppq / (double)beats, whole = std::floor(c);
        phase_ = (float)(c - whole); cycle_ = (uint32_t)(int64_t)whole;
    }
    float step(const ModLfoSettings& s)
    {
        phase_ += s.inc;
        if (phase_ >= 1.0f) { const float whole = std::floor(phase_); phase_ -= whole; cycle_ += (uint32_t)whole; }
        value += s.edge * (wave(s.shape) - value);
        return value;
    }
    float phase() const { return phase_; }

private:
    float draw(uint32_t cycle) const            // each cycle's random value: the same whenever the song passes it
    {
        uint32_t x = cycle * 2654435761u + seed_;
        x ^= x >> 16; x *= 0x7feb352du; x ^= x >> 15; x *= 0x846ca68bu; x ^= x >> 16;
        return (float)(x >> 8) * (1.0f / 8388608.0f) - 1.0f;
    }
    float wave(int shape) const
    {
        const float p = phase_;
        switch (shape)
        {
            case kLfoSine:     return fastSin01(p);
            case kLfoTriangle: return p < 0.5f ? 4.0f * p - 1.0f : 3.0f - 4.0f * p;
            case kLfoSawUp:    return 2.0f * p - 1.0f;
            case kLfoSawDown:  return 1.0f - 2.0f * p;
            case kLfoSquare:   return p < 0.5f ? 1.0f : -1.0f;
            case kLfoSteps:    return draw(cycle_);
            default:           { const float a = draw(cycle_), b = draw(cycle_ + 1u); return a + (b - a) * p * p * (3.0f - 2.0f * p); }
        }
    }
    float phase_ = 0.0f;
    uint32_t cycle_ = 0, seed_ = 1;
};

// ----- modulation envelope -------------------------------------------------------------------------
struct ModEnvSettings
{
    float attack = 1.0f, decay = 0.0f, sustain = 0.0f, release = 0.0f;
    // Times in ms, sustain 0..1, `stepSeconds` the length of one step.
    void set(float a, float d, float s, float r, float stepSeconds)
    {
        const float ms = 1000.0f * stepSeconds;
        attack = std::fmin(1.0f, ms / std::fmax(a, 0.001f));
        decay = std::exp(-4.6f * ms / std::fmax(d, 0.001f));
        release = std::exp(-6.9f * ms / std::fmax(r, 0.001f));
        sustain = s;
    }
};
struct ModEnv                   // straight attack, exponential decay and release; 0..1
{
    enum Stage { kIdle = 0, kAttack, kDecay, kRelease } stage = kIdle;
    float value = 0.0f;
    void on(bool fresh) { if (fresh) value = 0.0f; stage = kAttack; }
    void off() { if (stage != kIdle) stage = kRelease; }
    void reset() { stage = kIdle; value = 0.0f; }
    float step(const ModEnvSettings& s)
    {
        switch (stage)
        {
            case kAttack:  value += s.attack; if (value >= 1.0f) { value = 1.0f; stage = kDecay; } break;
            case kDecay:   value = s.sustain + (value - s.sustain) * s.decay; break;
            case kRelease: value *= s.release; if (value < 1.0e-5f) reset(); break;
            default: break;
        }
        return value;
    }
};

// ----- matrix --------------------------------------------------------------------------------------
// Pitch amounts are curved, so that small ones can be set: 10 % = 0.12 semitones, 50 % = 3, 100 % = 12.
inline float modPitchSemitones(float percent) { const float a = percent * 0.01f; return 12.0f * a * std::fabs(a); }
inline float modPitchPercent(float semitones) { const float a = 100.0f * std::sqrt(std::fabs(semitones) / 12.0f); return semitones < 0.0f ? -a : a; }

struct ModMatrix
{
    static constexpr int kSlots = 4;
    struct Slot { int src = 0, dst = 0; float amount = 0.0f; } slot[kSlots];
    uint32_t routed = 0;        // one bit per destination in use
    bool isRouted(int dst) const { return dst > 0 && (routed & (1u << dst)) != 0; }
    // Adds the slots up. Source 0 and destination 0 are Off. `dst` is cleared first.
    void apply(const float* src, float* dst, int numDst) const
    {
        for (int i = 0; i < numDst; ++i) dst[i] = 0.0f;
        if (routed == 0) return;
        for (const Slot& s : slot) if (s.dst != 0) dst[s.dst] += s.amount * src[s.src];
    }
};

} // namespace dsp
} // namespace mpc

#endif // MPC_DSP_MOD_H
