"""Writes footage/music.wav: an original 120 BPM electronic track, built to the demo's edit.

    python3 video/music.py [seconds]

Quiet pad intro, the groove comes in when Charm starts working, a lift on "submitted", a short
breakdown for the feedback, the full drop under the self-improvement loop, then a ringing last chord.
"""

import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, fftconvolve, sosfilt

SR = 44100
BPM = 120
BEAT = 60 / BPM
LENGTH = float(sys.argv[1]) if len(sys.argv) > 1 else 37.0
N = int(SR * (LENGTH + 2))
rng = np.random.default_rng(7)

# Section starts in seconds, lined up with the edit's shots.
GROOVE, SUBMITTED, BREAK, DROP, LIFT = 4.2, 9.8, 12.2, 15.8, 32.7
# The ringing last chord starts with the end card, 3.1 s before the end.
OUTRO = round(LENGTH - 3.1, 3)

# A minor: Am7, Fmaj7, C, G, one chord a bar (2 s).
CHORDS = [[57, 60, 64, 67], [53, 57, 60, 64], [48, 55, 60, 64], [55, 59, 62, 67]]
ROOTS = [45, 41, 48, 43]


def hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def lowpass(x, cut):
    return sosfilt(butter(2, cut, "low", fs=SR, output="sos"), x)


def highpass(x, cut):
    return sosfilt(butter(2, cut, "high", fs=SR, output="sos"), x)


def place(track, sound, at, gain=1.0):
    i = int(at * SR)
    if i >= len(track):
        return
    end = min(len(track), i + len(sound))
    track[i:end] += gain * sound[: end - i]


def saw(f, t):
    return 2 * ((f * t) % 1) - 1


def env(length, attack, release):
    n = round(length * SR)
    e = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    e[:a] = np.linspace(0, 1, a) if a else e[:a]
    if r:
        e[-r:] *= np.linspace(1, 0, r)
    return e


def level(t_points, values):
    """A volume curve over the whole track from (time, value) points."""
    t = np.arange(N) / SR
    return np.interp(t, t_points, values)


t_all = np.arange(N) / SR
bars = int(np.ceil(LENGTH / (4 * BEAT))) + 1

# Pad: detuned saws, filtered, one chord a bar.
pad = np.zeros(N)
for b in range(bars):
    start = b * 4 * BEAT
    length = 4 * BEAT + 0.6
    t = np.arange(int(length * SR)) / SR
    chord = CHORDS[b % 4]
    tone = sum(saw(hz(n) * d, t) for n in chord for d in (0.997, 1.003))
    place(pad, tone * env(length, 0.4, 0.6) / 8, start)
pad = lowpass(pad, 1400)

# Arp: plucked sixteenths over the chord, opening up as the track builds.
arp = np.zeros(N)
for i in range(int(LENGTH / (BEAT / 4)) + 1):
    at = i * BEAT / 4
    chord = CHORDS[int(at // (4 * BEAT)) % 4]
    note = chord[[0, 2, 1, 3, 2, 1, 3, 2][i % 8]] + 12
    t = np.arange(int(0.25 * SR)) / SR
    tone = (np.sin(2 * np.pi * hz(note) * t) + 0.3 * np.sin(4 * np.pi * hz(note) * t)) * np.exp(-t * 18)
    place(arp, tone, at, 0.22)

# Bass: offbeat eighths on the root.
bass = np.zeros(N)
for i in range(int(LENGTH / (BEAT / 2)) + 1):
    at = i * BEAT / 2
    if i % 2 == 0:
        continue
    root = ROOTS[int(at // (4 * BEAT)) % 4]
    t = np.arange(int(0.22 * SR)) / SR
    tone = np.tanh(2.2 * np.sin(2 * np.pi * hz(root) * t)) * env(0.22, 0.005, 0.08)
    place(bass, tone, at, 0.5)
bass = lowpass(bass, 500)

# Drums.
kick_t = np.arange(int(0.35 * SR)) / SR
kick_sound = np.sin(2 * np.pi * (45 * kick_t + 75 / 30 * (1 - np.exp(-30 * kick_t)))) * np.exp(-kick_t * 9)
snare_t = np.arange(int(0.25 * SR)) / SR
snare_sound = highpass(rng.standard_normal(len(snare_t)), 1800) * np.exp(-snare_t * 22) * 0.5 + np.sin(2 * np.pi * 190 * snare_t) * np.exp(-snare_t * 30) * 0.6
hat_t = np.arange(int(0.06 * SR)) / SR
hat_sound = highpass(rng.standard_normal(len(hat_t)), 7000) * np.exp(-hat_t * 70) * 0.35
kick, snare, hats = np.zeros(N), np.zeros(N), np.zeros(N)
duck = np.ones(N)
for i in range(int(LENGTH / BEAT) + 1):
    at = i * BEAT
    in_groove = GROOVE <= at < BREAK or DROP <= at < OUTRO
    if in_groove or (BREAK <= at < DROP and i % 4 == 0):
        place(kick, kick_sound, at)
        d = 1 - 0.55 * np.exp(-np.arange(int(0.3 * SR)) / SR * 12)
        j = int(at * SR)
        duck[j : j + len(d)] = np.minimum(duck[j : j + len(d)], d[: len(duck[j : j + len(d)])])
    if DROP <= at < OUTRO and i % 2 == 1:
        place(snare, snare_sound, at)
    if in_groove:
        place(hats, hat_sound, at + BEAT / 2)
        if at >= DROP:
            place(hats, hat_sound, at + BEAT / 4, 0.5)
            place(hats, hat_sound, at + 3 * BEAT / 4, 0.5)

# Riser into the drop and a soft impact on "submitted".
riser = np.zeros(N)
r_len = DROP - BREAK - 0.2
r_t = np.arange(int(r_len * SR)) / SR
noise = rng.standard_normal(len(r_t))
riser_sound = np.concatenate([highpass(noise[k : k + 2205], 300 + 8000 * (k / len(noise)) ** 2) for k in range(0, len(noise), 2205)])[: len(r_t)]
place(riser, riser_sound * (r_t / r_len) ** 3 * 0.09, BREAK + 0.2)
place(riser, highpass(rng.standard_normal(int(1.2 * SR)), 400) * np.exp(-np.arange(int(1.2 * SR)) / SR * 6) * 0.07, SUBMITTED)

mix = (
    pad * duck * level([0, 2, GROOVE, BREAK, BREAK + 0.5, DROP, OUTRO, LENGTH], [0.0, 0.9, 1.0, 1.0, 0.8, 1.0, 1.1, 0.9])
    + arp * level([0, GROOVE, GROOVE + 2, BREAK, DROP, LIFT, OUTRO], [0.25, 0.4, 0.8, 0.6, 1.0, 1.15, 0.6])
    + bass * duck * level([0, GROOVE - 0.01, GROOVE, BREAK, DROP - 0.01, DROP, OUTRO, OUTRO + 0.01], [0, 0, 1, 1, 0.3, 1, 1, 0])
    + kick * 0.9
    + snare * 0.55
    + hats
    + riser
)

# Ring out the last chord over the outro.
t = np.arange(int((LENGTH - OUTRO + 2) * SR)) / SR
last = sum(saw(hz(n) * d, t) for n in CHORDS[0] + [69, 72] for d in (0.996, 1.004))
place(mix, lowpass(last, 1800) * np.exp(-t * 0.9) * env(len(t) / SR, 0.02, 0.0) / 9, OUTRO)

# Room: a short reverb from decaying noise.
ir_t = np.arange(int(1.6 * SR)) / SR
ir = rng.standard_normal(len(ir_t)) * np.exp(-ir_t * 3.2)
wet = fftconvolve(mix, ir / np.abs(ir).sum() * 40)[:N]
out = mix + 0.22 * lowpass(wet, 5000)
out = np.tanh(1.1 * out / np.max(np.abs(out)) * 1.4) * 0.9
fade = level([0, 0.05, LENGTH - 0.8, LENGTH], [0, 1, 1, 0])
out = (out * fade)[: int(LENGTH * SR)]
stereo = np.stack([out, np.roll(out, 300) * 0.98 + out * 0.02], axis=1)
target = Path(__file__).resolve().parent / "footage" / "music.wav"
wavfile.write(target, SR, (stereo * 32767).astype(np.int16))
print(f"wrote {target}")
