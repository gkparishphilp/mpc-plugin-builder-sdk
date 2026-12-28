// mpc_modfx.h - the standard last three tabs of an instrument: MODS, MATRIX and FX.
//
// SPDX-License-Identifier: MIT
//
//   MODS     LFO 1, LFO 2 (Shape, Rate, Mode, Fade each), Mod Envelope (Attack, Decay, Sustain, Release)
//   MATRIX   four slots, one per column: Source, Destination, Amount
//   FX       Chorus (Amount, Rate, Depth, Type), Delay (Amount, Time, Feedback, Tone), Reverb (Amount, Size, Tone, Pre-delay)
//
// 36 parameters with the same ids, names, ranges and order in every instrument. The instrument brings its own lists of
// sources and destinations; docs/modfx.md has the order they go in, and the ui.json for the three tabs.
//
//   enum ParamIndex { pMaster, ..., MPC_MODFX_PARAMS(p), kNumParams };      // pL1Shape ... pRevPre, in one run
//   mpc::ModFx mods_;
//   struct Voice { ...; mpc::ModVoice mod; };
//
//   constructor        mods_.addParams(*this, sources, destinations, {{pL1Rate, 40.0f}, ...});   // own defaults: optional
//   formatValue()      if (mods_.formatValue(*this, index, plain, out)) return true;
//   prepare()          mods_.prepare(sampleRate, kTick);          // control ticks of kTick samples
//   reset()            mods_.reset();
//   each block         mods_.readBlock(*this, ctx);
//   note on            v.mod.noteOn(mods_, fresh);     note off:  v.mod.noteOff();
//   each tick          mods_.tick();                              // once, for the shared LFOs
//                      v.mod.tick(mods_);                         // each sounding voice: v.mod.lfo[0], lfo[1], env.value
//                      float src[kNumSources] = {0, v.mod.lfo[0], ...}, m[kNumDests];
//                      mods_.matrix.apply(src, m, kNumDests);     // m[dPitch] is in semitones, everything else +-1
//                      mods_.setShared(m);                        // from the newest voice: effects and LFO rates
//   audio              mods_.effects(L, R, n);

#ifndef MPC_MODFX_H
#define MPC_MODFX_H

#include <cstdio>
#include <string>
#include <utility>
#include <vector>

#include "mpc_plugin.h"
#include "dsp/fx.h"
#include "dsp/mod.h"
#include "dsp/tempo.h"

#define MPC_MODFX_PARAMS(x) \
    x##L1Shape, x##L1Rate, x##L1Mode, x##L1Fade, x##L2Shape, x##L2Rate, x##L2Mode, x##L2Fade, \
    x##MAttack, x##MDecay, x##MSustain, x##MRelease, \
    x##Src1, x##Src2, x##Src3, x##Src4, x##Dst1, x##Dst2, x##Dst3, x##Dst4, x##Amt1, x##Amt2, x##Amt3, x##Amt4, \
    x##Chorus, x##ChRate, x##ChDepth, x##ChType, x##Delay, x##DlyTime, x##DlyFdbk, x##DlyTone, \
    x##Reverb, x##RevSize, x##RevTone, x##RevPre

namespace mpc {

class ModFx
{
public:
    enum Offset { MPC_MODFX_PARAMS(k), kNumModFxParams };       // relative to first()

    dsp::ModLfoSettings lfo[2];
    dsp::ModLfo shared[2];
    dsp::ModEnvSettings env;
    dsp::ModMatrix matrix;

    // Declares the 36 parameters. Entry 0 of both lists is "Off". The destinations "Chorus", "Delay", "Reverb",
    // "LFO 1 Rate" and "LFO 2 Rate" are found by name; "Pitch" and anything starting with "Pitch " get the pitch curve.
    void addParams(Plugin& p, const std::vector<std::string>& sources, const std::vector<std::string>& destinations,
                   const std::vector<std::pair<int, float>>& defaults = {})
    {
        first_ = p.numParams(); numSources_ = (int)sources.size(); numDests_ = (int)destinations.size();
        for (int i = 0; i < numDests_ && i < 32; ++i)
        {
            const std::string& n = destinations[(size_t)i];
            if (n == "Pitch" || n.compare(0, 6, "Pitch ") == 0) pitchDests_ |= 1u << i;
            static const char* const shared[5] = {"Chorus", "Delay", "Reverb", "LFO 1 Rate", "LFO 2 Rate"};
            for (int k = 0; k < 5; ++k) if (n == shared[k]) sharedDst_[k] = i;
        }
        auto add = [&](Param q) { for (const auto& d : defaults) if (d.first == p.numParams()) q.def = d.second; p.addParam(q); };
        for (int l = 1; l <= 2; ++l)
        {
            const std::string id = "lfo" + std::to_string(l), name = "LFO " + std::to_string(l);
            add(choiceParam((id + "_shape").c_str(), (name + " Shape").c_str(), dsp::lfoShapeNames(), l == 1 ? dsp::kLfoSine : dsp::kLfoTriangle));
            add(floatParam((id + "_rate").c_str(), (name + " Rate").c_str(), 0.0f, 100.0f, dsp::lfoKnobForHz(l == 1 ? 5.0f : 0.5f), "", 1));
            add(choiceParam((id + "_mode").c_str(), (name + " Mode").c_str(), dsp::lfoModeNames(), dsp::kLfoFree));
            add(floatParam((id + "_fade").c_str(), (name + " Fade").c_str(), 0.0f, 5000.0f, 0.0f, "", 0, 0.4f));
        }
        add(logParam("menv_a", "Mod Attack", 1.0f, 10000.0f, 1.0f, "", 0));
        add(logParam("menv_d", "Mod Decay", 1.0f, 10000.0f, 500.0f, "", 0));
        add(floatParam("menv_s", "Mod Sustain", 0.0f, 100.0f, 0.0f, "%", 0));
        add(logParam("menv_r", "Mod Release", 1.0f, 10000.0f, 300.0f, "", 0));
        for (int row = 0; row < 3; ++row)
            for (int i = 1; i <= dsp::ModMatrix::kSlots; ++i)
            {
                const std::string n = std::to_string(i);
                if (row == 0)      add(choiceParam(("mtx_src" + n).c_str(), ("Source " + n).c_str(), sources, 0));
                else if (row == 1) add(choiceParam(("mtx_dst" + n).c_str(), ("Dest " + n).c_str(), destinations, 0));
                else               add(floatParam(("mtx_amt" + n).c_str(), ("Amount " + n).c_str(), -100.0f, 100.0f, 0.0f, "%", 0));
            }
        add(floatParam("fx_chorus", "Chorus", 0.0f, 100.0f, 0.0f, "%", 0));
        add(logParam("fx_chorate", "Chorus Rate", 0.05f, 8.0f, 0.55f, "Hz", 2));
        add(floatParam("fx_chodepth", "Chorus Depth", 0.0f, 100.0f, 55.0f, "%", 0));
        add(choiceParam("fx_chotype", "Chorus Type", {"Chorus", "Ensemble", "Flange", "Dual"}, 0));
        add(floatParam("fx_delay", "Delay", 0.0f, 100.0f, 0.0f, "%", 0));
        add(choiceParam("fx_dlytime", "Delay Time", dsp::divisionNames(), 9));                  // dotted eighth
        add(floatParam("fx_dlyfb", "Delay Fdbk", 0.0f, 100.0f, 40.0f, "%", 0));
        add(floatParam("fx_dlytone", "Delay Tone", 0.0f, 100.0f, 55.0f, "%", 0));
        add(floatParam("fx_reverb", "Reverb", 0.0f, 100.0f, 0.0f, "%", 0));
        add(floatParam("fx_revsize", "Reverb Size", 0.0f, 100.0f, 50.0f, "%", 0));
        add(floatParam("fx_revtone", "Reverb Tone", 0.0f, 100.0f, 50.0f, "%", 0));
        add(floatParam("fx_revpre", "Pre-delay", 0.0f, 100.0f, 10.0f, "ms", 0));
    }
    int first() const { return first_; }

    bool formatValue(const Plugin& p, int index, float plain, std::string& out) const
    {
        const int k = index - first_;
        char b[24];
        auto time = [&](float ms) { std::snprintf(b, sizeof b, ms < 1000.0f ? "%.0f ms" : "%.2f s", (double)(ms < 1000.0f ? ms : ms * 0.001f)); out = b; };
        switch (k)
        {
            case kL1Rate: case kL2Rate:
            {
                if (dsp::lfoIsSynced(p.getInt(index + 1))) { out = dsp::kLfoDivisions[dsp::lfoRateDivision(plain)].name; return true; }
                const float hz = dsp::lfoRateHz(plain);
                std::snprintf(b, sizeof b, hz < 1.0f ? "%.2f Hz" : "%.1f Hz", (double)hz);
                out = b; return true;
            }
            case kL1Fade: case kL2Fade: if (plain < 0.5f) out = "Off"; else time(plain); return true;
            case kMAttack: case kMDecay: case kMRelease: time(plain); return true;
            default: return false;
        }
    }

    // `stepSamples`: how many samples one tick() covers.
    void prepare(double sampleRate, int stepSamples)
    {
        sr_ = (float)sampleRate; step_ = (float)stepSamples / sr_;
        chorus_.prepare(sr_); delay_.prepare(sr_); reverb_.prepare(sr_);
        reset();
    }
    void reset()
    {
        shared[0].reset(0x5A3B1u); shared[1].reset(0xC0A57u); notes_ = 0;
        for (float& s : shared_) s = 0.0f;
        chorus_.reset(); delay_.reset(); reverb_.reset();
        for (float& m : mix_) m = -1.0f;                         // the first block takes the knobs as they are
    }

    void readBlock(const Plugin& p, const ProcessContext& ctx)
    {
        const Transport& t = ctx.transport;
        const double bpm = t.valid && t.tempoValid && t.bpm > 1.0 ? t.bpm : 120.0;
        const bool locked = t.valid && t.playing && t.ppqValid;
        auto get = [&](int k) { return p.get(first_ + k); };
        for (int i = 0; i < 2; ++i)
        {
            dsp::ModLfoSettings& s = lfo[i];
            const int o = i == 0 ? kL1Shape : kL2Shape, mode = p.getInt(first_ + o + 2);
            const float knob = get(o + 1) + 100.0f * shared_[3 + i], fade = get(o + 3) * 0.001f;
            s.shape = p.getInt(first_ + o); s.perNote = dsp::lfoIsPerNote(mode);
            s.beats = dsp::lfoIsSynced(mode) ? dsp::kLfoDivisions[dsp::lfoRateDivision(knob)].beats : 0.0f;
            s.inc = (s.beats > 0.0f ? dsp::beatsToHz(s.beats, bpm) : dsp::lfoRateHz(knob)) * step_;
            s.edge = 1.0f - std::exp(-step_ / 0.001f);
            s.fadeInc = fade < 0.0005f ? 1.0f : std::fmin(1.0f, step_ / fade);
            if (mode == dsp::kLfoSync && locked) shared[i].lockTo(t.ppqPos, s.beats);
        }
        env.set(get(kMAttack), get(kMDecay), get(kMSustain) * 0.01f, get(kMRelease), step_);

        matrix.routed = 0;
        for (int i = 0; i < dsp::ModMatrix::kSlots; ++i)
        {
            dsp::ModMatrix::Slot& s = matrix.slot[i];
            const float percent = get(kAmt1 + i);
            s.src = clamp(p.getInt(first_ + kSrc1 + i), 0, numSources_ - 1);
            s.dst = clamp(p.getInt(first_ + kDst1 + i), 0, numDests_ - 1);
            if (s.src == 0 || percent == 0.0f) s.dst = 0;
            if (s.dst == 0) continue;
            s.amount = (pitchDests_ >> s.dst) & 1u ? dsp::modPitchSemitones(percent) : percent * 0.01f;
            matrix.routed |= 1u << s.dst;
        }

        amount_[0] = get(kChorus) * 0.01f; amount_[1] = get(kDelay) * 0.01f; amount_[2] = get(kReverb) * 0.01f;
        choRate_ = get(kChRate); choDepth_ = get(kChDepth) * 0.01f; choType_ = p.getInt(first_ + kChType);
        delaySec_ = dsp::beatsToSeconds(dsp::divisionBeats(p.getInt(first_ + kDlyTime)), bpm);
        while (delaySec_ > dsp::PingPongDelay::kMaxSeconds) delaySec_ *= 0.5f;                   // too long for the buffer: halve, still in time
        delayFb_ = get(kDlyFdbk) * 0.01f; delayTone_ = get(kDlyTone) * 0.01f;
        revSize_ = get(kRevSize) * 0.01f; revTone_ = get(kRevTone) * 0.01f; revPre_ = get(kRevPre);
    }

    void tick() { for (int i = 0; i < 2; ++i) shared[i].step(lfo[i]); }
    uint32_t nextNote() { return ++notes_ * 0x9E3779B9u; }                                       // a seed for each note's own LFOs

    // The destinations every voice shares, from the newest voice's matrix result.
    void setShared(const float* m) { for (int k = 0; k < 5; ++k) shared_[k] = sharedDst_[k] > 0 ? m[sharedDst_[k]] : 0.0f; }

    // Chorus, then delay, then reverb, in place. An effect at 0 % costs nothing.
    void effects(float* L, float* R, int n)
    {
        const bool dl = matrix.isRouted(sharedDst_[1]), rv = matrix.isRouted(sharedDst_[2]);
        if (on(0, n, chorus_, false)) chorus_.process(L, R, n, mix_[0], choRate_, choDepth_, choType_);
        // Without a route the amount sets how loud the effect is; with one it sets how much is sent into it.
        if (on(1, n, delay_, dl)) delay_.process(L, R, n, dl ? kDelayLevel : mix_[1] * kDelayLevel, delaySec_, delayFb_, delayTone_, dl ? mix_[1] : 1.0f);
        if (on(2, n, reverb_, rv)) reverb_.process(L, R, n, rv ? 1.0f : mix_[2], revSize_, revTone_, revPre_, rv ? mix_[2] : 1.0f);
    }

private:
    static constexpr float kDelayLevel = 0.8f;                  // the first repeat at 100 %

    // The amount glides to its knob; at zero the effect is skipped and its memory cleared once. One with a route is never
    // skipped, because its tail has to ring on while the route is closed.
    template <typename Fx> bool on(int k, int n, Fx& fx, bool routed)
    {
        const float target = clamp(amount_[k] + shared_[k], 0.0f, 1.0f);
        float& mix = mix_[k];
        if (mix < 0.0f) mix = target;
        if (!routed && mix == 0.0f && target == 0.0f) return false;
        mix += (target - mix) * std::fmin(1.0f, 66.0f * (float)n / sr_);
        if (!routed && target == 0.0f && mix < 0.0005f) { mix = 0.0f; fx.reset(); return false; }
        return true;
    }

    int first_ = 0, numSources_ = 1, numDests_ = 1;
    int sharedDst_[5] = {};                                     // Chorus, Delay, Reverb, LFO 1 Rate, LFO 2 Rate; 0 = not offered
    uint32_t pitchDests_ = 0, notes_ = 0;
    float sr_ = 44100.0f, step_ = 0.0002f;
    float shared_[5] = {};
    float amount_[3] = {}, mix_[3] = {-1.0f, -1.0f, -1.0f};
    float choRate_ = 0.55f, choDepth_ = 0.55f, delaySec_ = 0.375f, delayFb_ = 0.4f, delayTone_ = 0.55f;
    float revSize_ = 0.5f, revTone_ = 0.5f, revPre_ = 10.0f;
    int choType_ = 0;
    dsp::Chorus chorus_;
    dsp::PingPongDelay delay_;
    dsp::SmallReverb reverb_;
};

// One note's own modulation.
struct ModVoice
{
    float lfo[2] = {};                                          // -1..1, faded in
    dsp::ModEnv env;                                            // env.value 0..1

    // `fresh`: the voice was silent. Otherwise (a mono synth playing on) the envelope and LFOs move on from where they are.
    void noteOn(ModFx& m, bool fresh)
    {
        const uint32_t seed = m.nextNote();
        for (int i = 0; i < 2; ++i)
        {
            own_[i].restart(seed + (uint32_t)i * 977u, m.lfo[i], fresh);
            fade_[i] = m.lfo[i].fadeInc >= 1.0f ? 1.0f : 0.0f;
        }
        env.on(fresh);
        if (fresh) refresh(m);
    }
    void noteOff() { env.off(); }
    void reset() { env.reset(); lfo[0] = lfo[1] = 0.0f; }
    void tick(const ModFx& m)
    {
        env.step(m.env);
        for (int i = 0; i < 2; ++i)
        {
            if (m.lfo[i].perNote) own_[i].step(m.lfo[i]);
            if (fade_[i] < 1.0f) fade_[i] = std::fmin(1.0f, fade_[i] + m.lfo[i].fadeInc);
        }
        refresh(m);
    }

private:
    void refresh(const ModFx& m) { for (int i = 0; i < 2; ++i) lfo[i] = fade_[i] * (m.lfo[i].perNote ? own_[i].value : m.shared[i].value); }
    dsp::ModLfo own_[2];
    float fade_[2] = {1.0f, 1.0f};
};

} // namespace mpc

#endif // MPC_MODFX_H
