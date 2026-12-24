"""Synthesise a rough guide soundtrack, cued from SHOTS: python sound.py out.wav

Placeholder sound for judging the edit, not a final mix.
"""
import sys
import wave

import numpy as np

from build_greybox import FPS, LAST, RANGES, STEP_BRO

SR = 44100
N = int(LAST / FPS * SR)
mix = np.zeros(N)
rng = np.random.default_rng(3)


def at(shot):
    return (RANGES[shot][0] - 1) / FPS


def add(t, y, g=1.0):
    i = int(t * SR)
    y = y[:max(0, N - i)]
    mix[i:i + len(y)] += g * y


def tt(d):
    return np.arange(int(d * SR)) / SR


def noise(d, lo, hi):
    n = int(d * SR)
    F = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    F[(f < lo) | (f > hi)] = 0
    y = np.fft.irfft(F, n)
    return y / (np.abs(y).max() + 1e-9)


def fade(y, a=.02, b=.05):
    e = np.ones(len(y))
    a, b = int(a * SR), int(b * SR)
    e[:a] = np.linspace(0, 1, a)
    e[-b:] = np.linspace(1, 0, b)
    return y * e


def beep(g=.12):
    t = tt(.3)
    return g * np.sin(2 * np.pi * 880 * t) * np.exp(-t * 9)


def thump(f0=95, f1=42, d=.4, k=11):
    t = tt(d)
    f = f1 + (f0 - f1) * np.exp(-t * 25)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * k)


leap, title = at("09_leap"), at("10_title")
# wind until the leap; shot 9 itself is near silence
add(0, fade(noise(leap, 80, 500), .8, .03) * (.6 + .4 * np.sin(np.arange(int(leap * SR)) / SR * 1.7)), .16)
for s in range(int(at("04_sword")) + 1):
    add(s, beep())
# Brothers: hum, plus a tick for each visor
t = tt(2)
add(at("02_brothers"), fade(sum(np.sin(2 * np.pi * f * t) / k for k, f in enumerate((55, 110, 165.5), 1)), .4, .1), .16)
for f in (9, 15, 21, 27, 35):
    add(at("02_brothers") + f / FPS, thump(1400, 700, .12, 40), .25)
# Grunts: clicking that thickens
c = 0.0
while c < 2:
    y = noise(.03, 1800, 6000) * np.exp(-tt(.03) * 150)
    add(at("03_grunts") + c, y, .3)
    c += rng.uniform(.03, .20 - .07 * c)
# chain-sword
t = tt(1.5)
f = 45 + 75 * np.clip((t - .25) / .5, 0, 1) + 6 * np.sin(t * 40)
ph = np.cumsum(f) / SR
add(at("04_sword"), fade(2 * (ph % 1) - 1 + .5 * noise(1.5, 300, 3000), .05, .1), .22)
# footfalls on the run cycle, then drums that build
for k in range(int(2.5 * 2 * STEP_BRO)):
    add(at("05_track") + k / (2 * STEP_BRO), thump(120, 50, .25, 18) + .25 * noise(.25, 200, 1500) * np.exp(-tt(.25) * 30), .55)
beat, i = at("05_track"), 0
while beat < leap - .02:
    p = (beat - at("05_track")) / (leap - at("05_track"))
    add(beat, thump(), (.35 + .35 * p) * (1 if i % 4 == 0 else .6))
    beat += .25 if beat < at("08a_visor") else .125
    i += 1
# swarm screeches
for k in range(9):
    d = rng.uniform(.3, .6)
    t = tt(d)
    fr = rng.uniform(900, 1700) * (1 + .5 * np.sin(np.pi * t / d)) + 90 * np.sin(t * 260)
    add(at("06_swarm") + .15 + k * .17, fade(np.sin(2 * np.pi * np.cumsum(fr) / SR), .05, .15), .09)
# riser through the fast cuts, cut dead at the leap
d = leap - at("08a_visor")
t = tt(d)
add(at("08a_visor"), (np.sin(2 * np.pi * np.cumsum(200 * 2 ** (2 * t / d)) / SR) + .7 * noise(d, 800, 7000)) * (t / d) ** 2, .28)
add(leap + .1, fade(np.sin(2 * np.pi * 3100 * tt(title - leap - .1)), .3, .02), .025)
# the hit, then the beacon again
t = tt(2.8)
add(title, thump(130, 30, 2.8, 1.6), .95)
add(title, noise(2.8, 40, 5000) * np.exp(-t * 5), .5)
add(title, sum(np.sin(2 * np.pi * f * t) for f in (523, 787, 1240, 1811)) * np.exp(-t * 3), .06)
add(title + 1, beep(.16))
add(title + 2, beep(.16))

mix = np.tanh(mix * 1.2) * .9
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((mix * 32767).astype("<i2").tobytes())
