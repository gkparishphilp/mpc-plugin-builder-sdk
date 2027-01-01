#!/usr/bin/env python3
"""bank.py - an instrument's built-in programs, written as text: one readable line per sound.

SPDX-License-Identifier: MIT

    python3 tools/bank.py build  plugins/<Name>      bank.txt -> src/Bank.inc (then run tools/build.py)
    python3 tools/bank.py check  plugins/<Name>      play every program and measure it
    python3 tools/bank.py level  plugins/<Name>      the same, then set every program's output level in bank.txt
    python3 tools/bank.py demo   plugins/<Name>      play them all into build/bank-demo.wav, with a list of start times
    python3 tools/bank.py import plugins/<Name>      print the plugin's present programs as bank.txt lines

The plugin needs a native build first: the parameter names, ranges and lists come from it. docs/bank.md has the format.
"""
import argparse
import cmath
import concurrent.futures
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST_SIM = os.path.join(ROOT, ".sdk-tools", "host_sim" + (".exe" if os.name == "nt" else ""))
TAGS = ("BASS", "LEAD", "KEYS", "PLUCK", "BELL", "CHORD", "PAD", "STRG", "VOX", "SEQ", "DRUM", "FX")
NAME_MAX = 24                                   # VST2's limit for a program name
TARGET_DB = -14.0                               # weighted loudness every program is levelled to
PEAK_DB = -1.5                                  # and the peak it may not pass
HARD_DB = 3.0                                   # and how far past full scale four notes at full velocity may push the limiter
KIT_DB = -20.0                                  # a drum kit: the average of a beat, and no more than full scale for a hard hit
KIT_HARD_DB = 0.0
KIT_STEP, KIT_LEAD, KIT_BEAT = 4 * 4096 / 44100.0, 0.02, 6.6     # the 16 pads one by one, each four windows long and starting well inside
                                                # the first, so that no short hit falls between two; then a beat
PADS = ("Kick", "Snare", "Clap", "Rim", "Closed Hat", "Open Hat", "Crash", "Bell", "Low Tom", "Mid Tom", "High Tom", "Perc 1", "Perc 2", "Perc 3", "Shaker", "Kick 2")
HEADROOM = 15.0                                 # programs are measured this much quieter, so that no peak is clipped
LFO_BEATS = {"8bars": 0, "4bars": 1, "2bars": 2, "1bar": 3, "1/2d": 4, "1/2": 5, "1/4d": 6, "1/2t": 7, "1/4": 8, "1/8d": 9,
             "1/4t": 10, "1/8": 11, "1/16d": 12, "1/8t": 13, "1/16": 14, "1/16t": 15, "1/32": 16, "1/32t": 17, "1/64": 18}
LFO_SHAPES = {"sine": 0, "tri": 1, "up": 2, "down": 3, "square": 4, "sh": 5, "smooth": 6}


def fail(msg):
    sys.exit("bank.py: ERROR: " + msg)


def norm(s):
    return re.sub(r"[^a-z0-9+#&/.-]", "", str(s).lower())


class Plugin:
    def __init__(self, project):
        self.project = project.rstrip("/")
        libs = [p for e in ("dylib", "so", "dll") for p in glob.glob(os.path.join(glob.escape(self.project), "build", "native", "*." + e))]
        if not libs:
            fail("no native build in %s: run tools/build.py first" % self.project)
        self.lib = libs[0]
        os.environ["MPC_PLUGIN_FOLDER"] = os.path.abspath(self.project)     # the native build has no Content folder beside it
        t = subprocess.run([HOST_SIM, self.lib, "describe"], capture_output=True, text=True).stdout
        d = json.loads(t[t.index("{"):])
        self.params, self.programs = d["params"], d["programs"]
        self.tags = {t: t for t in TAGS}
        self.same = {}
        self.index = {p["id"]: i for i, p in enumerate(self.params)}

    def kind(self, name):
        return self.tags.get(name.split()[0], "KIT" if "KIT" in self.tags.values() else "KEYS")

    def value(self, pid, text, where):
        if pid not in self.index:
            fail('%s: no parameter "%s"' % (where, pid))
        p = self.params[self.index[pid]]
        text = text.strip()
        if p["choices"]:
            for i, c in enumerate(p["choices"]):
                if norm(c) == norm(text):
                    return float(i)
            fail('%s: %s is one of %s, not "%s"' % (where, pid, " | ".join(p["choices"]), text))
        if text.lower() in ("on", "off"):
            return 1.0 if text.lower() == "on" else 0.0
        try:
            v = float(text)
        except ValueError:
            fail('%s: %s needs a number, got "%s"' % (where, pid, text))
        if not p["min"] - 1e-4 <= v <= p["max"] + 1e-4:
            fail("%s: %s=%g is outside %g to %g" % (where, pid, v, p["min"], p["max"]))
        return v


def parse_lfo(pl, n, text, out, where):
    shape, rate, mode, retrig = None, None, 0, False
    for w in text.split():
        k = w.lower()
        if k in LFO_SHAPES:
            shape = LFO_SHAPES[k]
        elif k == "rtg":
            retrig = True
        elif k.endswith("hz"):
            rate = max(0.0, min(100.0, 100.0 * math.log(float(k[:-2]) / 0.02) / math.log(1500.0)))
        elif k in LFO_BEATS:
            rate, mode = 100.0 * LFO_BEATS[k] / 18.0, 2
        elif re.fullmatch(r"f\d+", k):
            out["lfo%d_fade" % n] = float(k[1:])
        else:
            fail('%s: "%s" in lfo%d' % (where, w, n))
    if shape is not None:
        out["lfo%d_shape" % n] = float(shape)
    if rate is not None:
        out["lfo%d_rate" % n] = rate
    out["lfo%d_mode" % n] = float(mode + (1 if retrig else 0))


def parse_line(pl, line, groups, where):
    head, _, body = line.partition("|")
    out, routes = {}, []
    for item in [x.strip() for x in body.split(",") if x.strip()]:
        key, eq, val = item.partition("=")
        key, val = key.strip(), val.strip()
        if not eq:
            fail('%s: "%s" has no "="' % (where, item))
        if ">" in key:
            routes.append((key, val))
        elif key in ("lfo1", "lfo2"):
            parse_lfo(pl, int(key[3]), val, out, where)
        elif key in pl.same:
            out.update({pid: pl.value(pid, val, where) for pid in pl.same[key]})
        elif key in groups:
            words = val.split()
            if len(words) > len(groups[key]):
                fail("%s: %s takes at most %d values" % (where, key, len(groups[key])))
            for pid, w in zip(groups[key], words):
                if w != "-":
                    out[pid] = pl.value(pid, w.replace("_", " "), where)
        else:
            out[key] = pl.value(key, val, where)
    if len(routes) > 4:
        fail("%s: the matrix has four slots, not %d" % (where, len(routes)))
    if routes:
        empty = [s for s in (1, 2, 3, 4) if pl.params[pl.index["mtx_src%d" % s]]["default"] == 0]
        slots = empty + [s for s in (1, 2, 3, 4) if s not in empty]         # a slot with a default (vibrato) is used last
        for s, (key, val) in zip(slots, routes):
            src, _, dst = key.partition(">")
            amount = val
            if val.lower().endswith("st"):                                  # pitch, in semitones
                st = float(val[:-2])
                amount = str(round(math.copysign(100.0 * math.sqrt(abs(st) / 12.0), st), 2))
            out["mtx_src%d" % s] = pl.value("mtx_src%d" % s, src, where)
            out["mtx_dst%d" % s] = pl.value("mtx_dst%d" % s, dst, where)
            out["mtx_amt%d" % s] = pl.value("mtx_amt%d" % s, amount, where)
    return " ".join(head.split()), out


def read_bank(pl):
    path = os.path.join(pl.project, "bank.txt")
    groups = {"menv": ["menv_a", "menv_d", "menv_s", "menv_r"], "cho": ["fx_chorus", "fx_chorate", "fx_chodepth", "fx_chotype"],
              "dly": ["fx_delay", "fx_dlytime", "fx_dlyfb", "fx_dlytone"], "rev": ["fx_reverb", "fx_revsize", "fx_revtone", "fx_revpre"]}
    bank, seen = [], set()
    for n, raw in enumerate(open(path, encoding="utf-8"), 1):
        line, where = raw.split("#")[0].strip() if raw.lstrip().startswith("#") else raw.strip(), "bank.txt:%d" % n
        if not line:
            continue
        if line.startswith("tags "):                # an instrument's own categories, and the phrase they are played with
            names, _, like = line[5:].partition("=")
            pl.tags.update({t: like.strip() for t in names.split()})
            continue
        if line.startswith("same "):                # one value for several parameters
            name, _, ids = line[5:].partition("=")
            pl.same[name.strip()] = ids.split()
            for i in ids.split():
                if i not in pl.index:
                    fail('%s: no parameter "%s"' % (where, i))
            continue
        if line.startswith("def "):
            name, _, ids = line[4:].partition("=")
            groups[name.strip()] = ids.split()
            for i in ids.split():
                if i not in pl.index:
                    fail('%s: no parameter "%s"' % (where, i))
            continue
        name, values = parse_line(pl, line, groups, where)
        if len(name) > NAME_MAX:
            fail('%s: "%s" is over %d characters' % (where, name, NAME_MAX))
        if name.lower() in seen:
            fail('%s: "%s" is in the bank twice' % (where, name))
        if bank and name.split()[0] not in pl.tags:
            fail('%s: "%s" must start with one of %s' % (where, name, " ".join(pl.tags)))
        seen.add(name.lower())
        bank.append({"name": name, "values": values, "line": n})
    return path, bank


def build(pl):
    path, bank = read_bank(pl)
    out = ["// Generated from bank.txt by tools/bank.py. Do not edit: change bank.txt and run it again.",
           "// Included inside addPrograms(). Each program starts from the parameters' defaults; a number is a parameter's index.",
           "{",
           "    const auto bank = [this](const char* name, std::initializer_list<std::pair<int, float>> changes)",
           "    {",
           "        std::vector<float> v;",
           "        for (int i = 0; i < numParams(); ++i) v.push_back(param(i).def);",
           "        for (const auto& c : changes) v[(size_t)c.first] = c.second;",
           "        addProgram(name, std::move(v));",
           "    };"]
    for b in bank:
        items = []
        for pid, v in sorted(b["values"].items(), key=lambda x: pl.index[x[0]]):
            s = "%.6g" % v
            items.append("{%d, %s%sf}" % (pl.index[pid], s, "" if "." in s or "e" in s else "."))
        out.append('    bank("%s", {%s});' % (b["name"], ", ".join(items)))
    out.append("}")
    with open(os.path.join(pl.project, "src", "Bank.inc"), "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    counts = {}
    for b in bank:
        counts[b["name"].split()[0]] = counts.get(b["name"].split()[0], 0) + 1
    print("%d programs: %s" % (len(bank), ", ".join("%s %d" % (t, counts[t]) for t in pl.tags if t in counts)))


# ---------------------------------------------------------------------------------------------------- measuring
def phrase(tag):
    """(notes for host_sim, seconds, the long first note)."""
    def seq(notes, at, step, length, vel=100):
        return ["%g:%d:%d:%g" % (at + i * step, n, vel if i % 3 == 0 else vel - 22, length) for i, n in enumerate(notes)]
    if tag in ("KIT", "LOOP"):                  # every pad by itself, then two bars
        beat = [(0, 36), (3, 36), (8, 36), (10, 36), (4, 37), (12, 37), (12, 38), (14, 41), (7, 39), (6, 43), (13, 46), (15, 44), (11, 47)]
        beat += [(s, 40) for s in range(0, 14, 2)] + [(s, 50) for s in range(1, 16, 4)]
        return (["%.5f:%d:110:0.1" % (i * KIT_STEP + KIT_LEAD, 36 + i) for i in range(16)] + ["%g:42:100:0.1" % KIT_BEAT]
                + ["%g:%d:%d:0.1" % (KIT_BEAT + (bar * 16 + s) * 0.125, n, 80 if n in (40, 50) else 110) for bar in range(2) for s, n in beat]), 11, 36
    if tag == "BASS":
        return ["0:36:100:1"] + seq([36, 36, 48, 39, 43, 36, 31, 34], 1.25, 0.25, 0.22), 6, 36
    if tag == "LEAD":
        return ["0:60:100:1"] + seq([60, 63, 67, 70, 72, 67, 63, 65], 1.25, 0.25, 0.24), 6, 60
    if tag == "DRUM":
        return ["0:48:110:0.2"] + seq([48, 48, 48, 55, 48, 60], 1.25, 0.375, 0.1, 110), 5, 48
    if tag in ("PAD", "STRG", "FX", "VOX"):
        return ["0:60:95:2"] + ["2.2:%d:90:2" % n for n in (48, 60, 63, 67)], 8, 60
    if tag == "CHORD":
        return ["0:48:100:1", "1.25:51:100:0.4", "1.75:46:100:0.4", "2.25:48:100:1"], 6, 48
    return ["0:60:100:1"] + ["1.25:%d:95:1" % n for n in (48, 60, 63, 67)] + seq([72, 67, 63, 60], 2.5, 0.25, 0.2), 6, 60


TWIDDLE = {}


def fft(a):
    n = len(a)
    a = list(a)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    size = 2
    while size <= n:
        half, w = size // 2, TWIDDLE.setdefault(size, None) or [cmath.exp(-2j * math.pi * k / size) for k in range(size // 2)]
        TWIDDLE[size] = w
        for s in range(0, n, size):
            for k in range(half):
                u, t = a[s + k], a[s + k + half] * w[k]
                a[s + k], a[s + k + half] = u + t, u - t
        size *= 2
    return a


N = 4096
WINDOW = [0.5 - 0.5 * math.cos(2 * math.pi * i / N) for i in range(N)]


def weight(f):
    """About the ear's: bass counts for less, 2 to 6 kHz for a little more."""
    f2 = f * f
    a = 12194.0 ** 2 * f2 * f2 / ((f2 + 20.6 ** 2) * math.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2)) * 1.2589
    return math.sqrt(max(a, 1e-9))              # half an A curve, in dB: full A forgives far too much bass


def measure(job):
    lib, i, name, tag, out_name, out_value, out_min = job
    low = min(HEADROOM, out_value - out_min)
    notes, seconds, root = phrase(tag)
    hard = None
    if tag not in ("BASS", "LEAD", "DRUM"):
        with tempfile.TemporaryDirectory() as tmp:
            wav, far = os.path.join(tmp, "h.wav"), min(20.0, out_value - out_min)
            r = subprocess.run([HOST_SIM, lib, "render", "--out", wav, "--program", str(i), "--set", "%s=%g" % (out_name, out_value - far), "--seconds", "2.5",
                                "--notes", ",".join("0.05:%d:127:1.8" % n for n in ((36, 37, 40, 42) if tag in ("KIT", "LOOP") else (48, 55, 60, 64)))], capture_output=True, text=True)
            if r.returncode == 0:
                data = open(wav, "rb").read()
                data = data[data.index(b"data") + 8:]
                x = struct.unpack("<%dh" % (len(data) // 2), data[:len(data) // 2 * 2])
                hard = 20 * math.log10(max(max(x), -min(x), 1) / 32768.0) + far
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "p.wav")
        r = subprocess.run([HOST_SIM, lib, "render", "--out", wav, "--program", str(i), "--set", "%s=%g" % (out_name, out_value - low), "--seconds", str(seconds), "--notes", ",".join(notes)],
                           capture_output=True, text=True)
        if r.returncode:
            return {"i": i, "name": name, "error": (r.stderr or r.stdout).strip()[-200:]}
        data = open(wav, "rb").read()
    cpu = float(re.search(r"CPU ([0-9.]+)%", r.stdout).group(1))
    at = data.index(b"data")
    x = struct.unpack("<%dh" % (len(data[at + 8:]) // 2), data[at + 8:len(data) - (len(data) - at - 8) % 2])
    L, R = x[0::2], x[1::2]
    sr = 44100.0
    peak = max(max(L), -min(L), max(R), -min(R)) / 32768.0 * 10 ** (low / 20)
    edges = [40.0 * 2 ** (k * 0.4) for k in range(24)]
    W = [weight(max(k, 1) * sr / N) ** 2 for k in range(N // 2)]
    frames, bands, cent = [], [], [0.0, 0.0]
    tuned = total = 0.0
    f0 = 440.0 * 2 ** ((root - 69) / 12.0)
    offset = 0.0
    for s in range(0, len(L) - N, N):
        # left in the real part, right in the imaginary part: two spectra for one transform
        z = fft([complex(L[s + k], R[s + k]) * WINDOW[k] / 32768.0 for k in range(N)])
        offset = max(offset, abs(z[0].real) / (N * 0.5), abs(z[0].imag) / (N * 0.5))      # windowed, so a low note's part cycle does not count
        p = [0.0] * (N // 2)
        for k in range(1, N // 2):
            p[k] = (abs(z[k]) ** 2 + abs(z[N - k]) ** 2) * 0.5 / (N * N * 0.09375)
        frames.append(sum(p[k] * W[k] for k in range(N // 2)) * 10 ** (low / 10))
        b = []
        for lo in edges:
            a, c = max(1, int(lo * N / sr)), max(2, int(lo * 1.3195 * N / sr) + 1)
            b.append(sum(p[a:c]))
        bands.append(b)
        for k in range(2, N // 2):
            cent[0] += p[k] * W[k] * k * sr / N
            cent[1] += p[k] * W[k]
        if 0.05 < s / sr < 0.8:
            for k in range(3, int(1500 * N / sr)):
                f = k * sr / N
                h = f / (f0 * 0.5)
                total += p[k]
                if abs(h - round(h)) * f0 * 0.5 < 1.6 * sr / N and round(h) > 0:
                    tuned += p[k]
    beat = int(KIT_BEAT * sr / N) + 1
    loud = sum(frames[beat:beat + 43]) / 43 if tag in ("KIT", "LOOP") else sorted(frames)[-5]      # what the loudest half second reaches: a short sound is not judged by its silence
    db = lambda v: 10.0 * math.log10(max(v, 1e-12))
    # the shape of the sound, whatever its level: band energies in every frame of the first note (so a wobble differs from
    # a steady sound), then in four parts of the phrase
    quarter, shape = max(1, len(bands) // 4), []
    for b in bands[:10]:
        shape += [db(v + 1e-6 * loud) for v in b]
    for q in range(4):
        part = bands[q * quarter:(q + 1) * quarter]
        shape += [db(sum(b[k] for b in part) / len(part) + 1e-6 * loud) for k in range(24)]
    pads = None
    if tag in ("KIT", "LOOP"):
        pads, shape = [], []
        for i in range(16):
            a = 4 * i
            pads.append(db(max(frames[a:a + 3])))
            top = 1e-4 * max(sum(b) for b in bands[a:a + 4])        # each pad against its own level, and 40 dB down is silence
            shape += [db(v + top) - db(top) for b in bands[a:a + 4] for v in b]
            side = [sum(v * v for v in ch[a * N:(a + 1) * N]) + 1.0 for ch in (L, R)]
            shape += [0.7 * db(side[0] / side[1])] * 24             # and where it sits
    mean = sum(shape) / len(shape)
    return {"i": i, "name": name, "hard": hard, "pads": pads, "peak": 20 * math.log10(max(peak, 1e-6)), "loud": db(loud), "bright": cent[0] / max(cent[1], 1e-15),
            "tail": db(sum(frames[-3:]) / 3), "tuned": tuned / max(total, 1e-15), "cpu": cpu, "offset": offset * 10 ** (low / 20), "shape": [v - mean for v in shape]}


def check(pl, verbose=True):
    if os.path.isfile(os.path.join(pl.project, "bank.txt")):
        read_bank(pl)
    kind = pl.kind
    jobs = [(pl.lib, i, p["name"], kind(p["name"]), pl.params[0]["name"], p["values"][0], pl.params[0]["min"]) for i, p in enumerate(pl.programs)]
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) - 2)) as ex:
        res = list(ex.map(measure, jobs))
    problems = []
    cpus = sorted(r["cpu"] for r in res if "cpu" in r)
    for r in res:
        if "error" in r:
            problems.append("%s: does not render: %s" % (r["name"], r["error"]))
            continue
        tag = kind(r["name"])
        target, most = (KIT_DB, KIT_HARD_DB) if tag in ("KIT", "LOOP") else (TARGET_DB, HARD_DB)
        flags = []
        if tag == "KIT":
            usual = sorted(r["pads"])[8]
            for pad, v in zip(PADS, r["pads"]):
                if v < usual - 20 or v > usual + 9:
                    flags.append("%s is %+.0f dB from the other pads" % (pad, v - usual))
        if r["loud"] < -45:
            flags.append("almost silent")
        elif r["loud"] > target + 2 or (r["loud"] < target - 3 and r["peak"] < PEAK_DB - 2 and (r["hard"] is None or r["hard"] < most - 1)):
            flags.append("loudness %.1f dB, not %.0f" % (r["loud"], target))
        if r["peak"] > -0.3:
            flags.append("peaks at %.1f dB" % r["peak"])
        if r["hard"] is not None and r["hard"] > most + 0.5:
            flags.append("a hard hit or chord goes %.1f dB past full scale" % r["hard"])
        if r["offset"] > (0.25 if tag in ("BASS", "KIT", "LOOP") else 0.1):       # a sub bass has real movement this low
            flags.append("the waveform sits %.0f %% off centre (DC offset)" % (100 * r["offset"]))
        if r["tail"] > r["loud"] - 15 and tag not in ("PAD", "FX", "STRG", "VOX", "KIT", "LOOP"):
            flags.append("still sounding at the end (%.0f dB)" % r["tail"])
        if r["tuned"] < 0.5 and tag not in ("DRUM", "FX", "BELL", "CHORD", "KIT", "LOOP"):
            flags.append("only %.0f %% of it is on the note's harmonics" % (100 * r["tuned"]))
        if r["cpu"] > max(1.0, 3.0 * cpus[len(cpus) // 2]):
            flags.append("CPU %.2f %%, the median is %.2f" % (r["cpu"], cpus[len(cpus) // 2]))
        if verbose:
            print("%3d %-24s loud %6.1f  peak %5.1f  bright %5.0f Hz  tail %5.0f  tuned %3.0f%%  cpu %.2f%s" % (
                r["i"], r["name"], r["loud"], r["peak"], r["bright"], r["tail"], 100 * r["tuned"], r["cpu"], "   <-- " + "; ".join(flags) if flags else ""))
        problems += ["%s: %s" % (r["name"], f) for f in flags]
    ok = [r for r in res if "shape" in r]
    for a in range(len(ok)):
        for b in range(a + 1, len(ok)):
            if phrase(kind(ok[a]["name"])) != phrase(kind(ok[b]["name"])):
                continue
            d = math.sqrt(sum((x - y) ** 2 for x, y in zip(ok[a]["shape"], ok[b]["shape"])) / len(ok[a]["shape"]))
            if d < (1.2 if ok[a]["pads"] else 2.5):           # kits share their voices, so they measure closer: an 808 and a 909 are 2 dB apart
                problems.append("%s and %s measure almost the same (%.1f dB apart)" % (ok[a]["name"], ok[b]["name"], d))
    print("%d programs, %d to look at" % (len(res), len(problems)))
    for p in problems:
        print("  " + p)
    return res


def level(pl):
    path, bank = read_bank(pl)
    if [b["name"] for b in bank] != [p["name"] for p in pl.programs]:
        fail("the plugin was not built from this bank.txt: run bank.py build and tools/build.py first")
    res = check(pl, verbose=False)
    p0 = pl.params[0]
    lines = open(path, encoding="utf-8").read().split("\n")
    worst = 0.0
    for b, r, prog in zip(bank, res, pl.programs):
        if "loud" not in r or r["loud"] < -60:
            continue
        target, most = (KIT_DB, KIT_HARD_DB) if r["pads"] else (TARGET_DB, HARD_DB)
        move = target - r["loud"]
        if r["peak"] + move > PEAK_DB:
            move = PEAK_DB - r["peak"]
        if r["hard"] is not None and r["hard"] + move > most:
            move = most - r["hard"]
        v = max(p0["min"], min(p0["max"], prog["values"][0] + move))
        worst = max(worst, abs(v - prog["values"][0]))
        text = lines[b["line"] - 1]
        head, _, body = text.partition("|")
        items = [x.strip() for x in body.split(",") if x.strip() and x.split("=")[0].strip() != p0["id"]]
        lines[b["line"] - 1] = "%s | %s" % (head.rstrip(), ", ".join(["%s=%.1f" % (p0["id"], v)] + items))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("levels set; the largest change was %.1f dB. Build and check again." % worst)


def play(job):
    lib, i, tag, wav = job
    notes, seconds, _ = phrase(tag)
    subprocess.run([HOST_SIM, lib, "render", "--out", wav, "--program", str(i), "--seconds", str(seconds), "--notes", ",".join(notes)],
                   capture_output=True, check=True)
    data = open(wav, "rb").read()
    return data[data.index(b"data") + 8:]


def demo(pl):
    """Every program in turn, in one WAV, and a list of where each starts."""
    if os.path.isfile(os.path.join(pl.project, "bank.txt")):
        read_bank(pl)
    wav, at, times = os.path.join(pl.project, "build", "bank-demo.wav"), 0, []
    with tempfile.TemporaryDirectory() as tmp:
        jobs = [(pl.lib, i, pl.kind(p["name"]), os.path.join(tmp, "%d.wav" % i)) for i, p in enumerate(pl.programs)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            parts = list(ex.map(play, jobs))
    for p, part in zip(pl.programs, parts):
        times.append("%3d:%02d  %s" % (at // 60, at % 60, p["name"]))
        at += len(part) / 4 / 44100.0
    data = b"".join(parts)
    with open(wav, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 2, 44100, 176400, 4, 16) + b"data" + struct.pack("<I", len(data)) + data)
    with open(wav[:-4] + ".txt", "w", encoding="utf-8") as f:
        f.write("\n".join(times) + "\n")
    print("wrote %s (%d:%02d) and the list of start times beside it" % (wav, at // 60, at % 60))


def importer(pl):
    for p in pl.programs:
        items, slots = [], {}
        for par, v in zip(pl.params, p["values"]):
            if abs(v - par["default"]) < 1e-4:
                continue
            if par["id"].startswith("mtx_"):
                slots[int(par["id"][-1])] = True
                continue
            items.append("%s=%s" % (par["id"], par["choices"][int(round(v))] if par["choices"] else "%.4g" % v))
        for s in sorted(slots):
            g = lambda k: int(round(p["values"][pl.index["mtx_%s%d" % (k, s)]]))
            src, dst = pl.params[pl.index["mtx_src%d" % s]]["choices"][g("src")], pl.params[pl.index["mtx_dst%d" % s]]["choices"][g("dst")]
            amount = p["values"][pl.index["mtx_amt%d" % s]]
            if src != "Off" and dst != "Off" and amount:
                items.append("%s>%s=%.4g" % (norm(src), norm(dst), amount))
            elif pl.params[pl.index["mtx_src%d" % s]]["default"] != 0:
                items.append("mtx_amt%d=0" % s)
        print("%s | %s" % (p["name"], ", ".join(items)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["build", "check", "level", "demo", "import"])
    ap.add_argument("project")
    a = ap.parse_args()
    {"build": build, "check": check, "level": level, "demo": demo, "import": importer}[a.command](Plugin(a.project))


if __name__ == "__main__":
    main()
