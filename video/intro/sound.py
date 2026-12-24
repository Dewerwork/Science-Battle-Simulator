"""The soundtrack, synthesised from scratch and cued from the picture: python sound.py out.wav

Shot starts come from SHOTS, footfalls from cues.json (written with the scene),
and every sound with a place on screen is panned and faded by the shot's camera.
"""
import json
import math
import os
import sys
import wave

import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

from build_greybox import FPS, HERE, LAST, RANGES, camera

SR = 48000
LEVEL = .72               # set so the whole piece sits near -15 LUFS
N = int(LAST / FPS * SR)
rng = np.random.default_rng(3)
dry, wet = np.zeros((2, N)), np.zeros((2, N))       # wet goes through the open-air echo


def at(shot, frame=0):
    return (RANGES[shot][0] - 1 + frame) / FPS


def when(frame):
    return (frame - 1) / FPS


def add(t, y, g=1.0, pan=0.0, echo=.25):
    """pan -1 left .. 1 right, equal power; a pair sweeps."""
    i = int(t * SR)
    y = y[:max(0, N - i)]
    a = (np.clip(np.interp(np.linspace(0, 1, len(y)), np.linspace(0, 1, np.size(pan)), np.atleast_1d(pan)), -1, 1) + 1) * math.pi / 4
    for ch, k in enumerate((np.cos(a), np.sin(a))):
        dry[ch, i:i + len(y)] += g * k * y * 1.414
        wet[ch, i:i + len(y)] += g * k * y * 1.414 * echo


def tt(d):
    return np.arange(int(d * SR)) / SR


def band(y, lo=None, hi=None, order=2):
    if lo and hi:
        return sosfilt(butter(order, (lo, hi), "band", fs=SR, output="sos"), y)
    return sosfilt(butter(order, lo or hi, "high" if lo else "low", fs=SR, output="sos"), y)


def noise(d, lo=None, hi=None):
    y = rng.standard_normal(int(d * SR) + 2000)
    y = band(y, lo, hi)[2000:] if lo or hi else y[2000:]
    return y / (np.abs(y).max() + 1e-9)


def env(y, a=.01, b=.05):
    n, m = max(1, int(a * SR)), max(1, int(b * SR))
    y = y.copy()
    y[:n] *= np.linspace(0, 1, n)[:len(y)] ** .7
    y[-m:] *= np.linspace(1, 0, m)[-len(y):] ** 1.5
    return y


def tone(f, d=None, shape="sin"):
    """f in Hz, a number (with d seconds) or a curve."""
    f = np.full(int(d * SR), float(f)) if d else f
    p = np.cumsum(f) / SR
    return np.sin(math.tau * p) if shape == "sin" else 2 * (p % 1) - 1


def curve(d, *keys):
    """Straight lines through (second, value)."""
    return np.interp(tt(d), *zip(*keys))


def drive(y, k):
    return np.tanh(y * k) / np.tanh(k)


# ---------------------------------------------------------------- instruments
def thud(f0=95, f1=36, d=.5, k=9):
    t = tt(d)
    return tone(f1 + (f0 - f1) * np.exp(-t * 28)) * np.exp(-t * k)


def clank(f, d=.35, k=16):
    """Struck plate: a handful of partials that do not line up."""
    t = tt(d)
    return sum(np.sin(math.tau * f * r * t + r) * np.exp(-t * k * (1 + q * .6)) / (1 + q * .7) for q, r in enumerate((1, 1.51, 2.27, 3.16, 4.43, 5.87))) / 2.5


def crunch(d=.18, lo=700, hi=5200, k=26):
    y = noise(d, lo, hi) * np.exp(-tt(d) * k)
    return y * (.4 + .6 * (rng.random(len(y)) > .55))


def tick(f=3200, d=.035):
    return (noise(d, 1500, 9000) * .6 + tone(f, d)) * np.exp(-tt(d) * 190)


def step(size=1.0):
    y = np.zeros(int(.6 * SR))
    for off, z, g in ((0, thud(105 / size, 34 / size, .55, 9), 1.0), (.008, crunch(), .42), (.018, clank(rng.uniform(150, 230) / size), .30), (.075, clank(rng.uniform(310, 420), .2, 28), .10)):
        i = int(off * SR)
        y[i:i + len(z)] += g * z[:len(y) - i]
    return y


def drum(g=1.0, deep=1.0):
    y = thud(135 * deep, 44 * deep, .9, 5.5)
    y[:int(.05 * SR)] += .5 * noise(.05, 200, 2600) * np.exp(-tt(.05) * 90)
    return g * drive(y, 1.6)


def braam(notes, d, a=.03, dark=900):
    """Low brass wall: detuned saws opening and closing."""
    y = sum(tone(f * (1 + c), d, "saw") for f in notes for c in (-.006, -.002, .003, .007))
    y = drive(y / len(notes) / 2, 1.8)
    e = curve(d, (0, 0), (a, 1), (d * .35, .75), (d, 0))
    return (band(y, hi=dark, order=2) + .35 * band(y, dark, dark * 2.6)) * e


def motor(f, rattle=1.0):
    """Two-stroke chainsaw: rough saw wave, breathy exhaust, and the chain ticking round."""
    n = len(f)
    wob = f * (1 + .035 * band(rng.standard_normal(n), hi=30) * 6)
    p = np.cumsum(wob) / SR
    y = (2 * (p % 1) - 1) + .7 * (2 * (p * .5 % 1) - 1) + .35 * np.sign(np.sin(math.tau * p * 2))
    y = drive(y + .55 * noise(n / SR, 150, 4200)[:n] * (.4 + .6 * (np.sin(math.tau * p) > 0)), 2.0)
    chain = noise(n / SR, 2500, 9000)[:n] * np.clip(np.sin(math.tau * p * 3.02), 0, 1) ** 4
    return band(y, 60, 3400) + .45 * rattle * chain


def screech(d, f0, f1, rough=90, bend=.5):
    """Insect shriek: a bent tone torn up by fast flutter, with rasp on top."""
    t = tt(d)
    f = np.linspace(f0, f1, len(t)) * (1 + bend * np.sin(math.pi * t / d) ** 1.5)
    f = f * (1 + .05 * np.sin(math.tau * 27 * t) + .02 * band(rng.standard_normal(len(t)), hi=80) * 8)
    am = .55 + .45 * np.sign(np.sin(math.tau * rough * t * (1 + .2 * t / d)))
    y = (tone(f) + .6 * tone(f * 1.497) + .4 * tone(f * 2.03, shape="saw")) * am
    y = drive(y + .8 * noise(d, 1800, 8000) * am, 1.7)
    return env(band(y, 350, 9000), .025, d * .4)


def chitter(d, dense=26):
    y = np.zeros(int(d * SR))
    c = 0.0
    while c < d - .04:
        z = tick(rng.uniform(1900, 4600), .03) * rng.uniform(.3, 1)
        i = int(c * SR)
        y[i:i + len(z)] += z[:len(y) - i]
        c += rng.exponential(1 / dense) * (2.6 if rng.random() < .08 else .8)
    return y


def whoosh(d, lo, hi, peak=.6):
    """Air pushed aside: noise whose pitch and level swell and fall."""
    t, y = tt(d), np.zeros(int(d * SR))
    e = np.where(t < peak * d, (t / (peak * d)) ** 2.4, np.clip(1 - (t - peak * d) / (d * (1 - peak)), 0, 1) ** 1.8)
    for k in range(6):
        c = lo * (hi / lo) ** (k / 5)
        y += noise(d, c * .75, c * 1.35) * e ** (1 + k * .5)
    return y / 3


def beep(f=880, g=1.0):
    t = tt(.5)
    return g * (tone(f, .5) + .25 * tone(f * 2, .5)) * np.exp(-t * 10) * np.clip(t / .004, 0, 1)


def place(shot, f, x, y, z=1.0):
    """Pan and loudness of a spot on the ground as the shot's camera hears it."""
    a, b = RANGES[shot]
    t0 = RANGES["08a_visor"][0] if shot.startswith("08") else a
    c, tgt, lens = camera(shot, (f - t0) / FPS, (f - a) / (b - a))
    fx, fy = tgt[0] - c[0], tgt[1] - c[1]
    n = math.hypot(fx, fy) or 1
    fx, fy = fx / n, fy / n
    dx, dy = x - c[0], y - c[1]
    side, ahead = dx * fy - dy * fx, dx * fx + dy * fy
    d = math.sqrt(dx * dx + dy * dy + (z - c[2]) ** 2)
    if shot == "07_top":
        side, ahead = x, 12
    return float(np.clip(side / max(2.5, abs(ahead) + 1.5), -1, 1)) * .85, 1 / (1 + (d / 5.5) ** 1.3)


T = {s: at(s) for s in RANGES}
leap, title, END = T["09_leap"], T["10_title"], LAST / FPS

# ---------------------------------------------------------------- the place
d = leap + .05
air = np.stack([noise(d, 90, 700), noise(d, 90, 700)])
gust = .55 + .30 * np.sin(math.tau * .13 * tt(d) + 1) + .15 * np.sin(math.tau * .37 * tt(d))
level = np.interp(tt(d), [0, .8, 7, 8.4, 9.5, T["07_top"], T["07_top"] + .1, T["08a_visor"], d - .04, d], [0, 1, 1, .7, .45, .45, 1.1, 1.0, .4, 0])
for ch in (0, 1):
    dry[ch, :len(air[ch])] += .15 * air[ch] * gust * level
    dry[ch, :len(air[ch])] += .035 * noise(d, 1800, 5200) * gust ** 3 * level
for s in range(0, 8):                       # the beacon, once a second, as it blinks
    add(s, beep(), .075 if s < 3 else .04, 0, 1.4)
add(1.2, env(noise(1.5, 180, 420) * np.sin(math.tau * 5.5 * tt(1.5)) ** 2, .5, .7), .05, -.7, 2.0)      # a wreck groans
add(.05, env(tone(36.7, 7.2) + .5 * tone(55, 7.2) + .3 * tone(73.6, 7.2), 1.6, .6), .13, 0, .2)

# ---------------------------------------------------------------- the Brothers wake
t0 = T["02_brothers"]
hum = env(band(sum(tone(f, 6.1, "saw") / k for k, f in enumerate((55, 110.4, 164.6), 1)), hi=420), .5, .3)
add(t0, hum * np.interp(tt(6.1), [0, 2, 4, 4.05, 6.1], [.6, 1, .9, .35, .5]), .10, -.15)
for i, f in enumerate((9, 15, 21, 27, 35)):
    big = 1.6 if f == 35 else 1
    p = (-.65, .35, -.35, .7, .1)[i]
    add(at("02_brothers", f), clank(260 / big, .3, 20) + thud(170 / big, 60, .3, 15), .20 * big, p, .5)
    add(at("02_brothers", f), env(tone(curve(.45, (0, 240 / big), (.12, 900 / big), (.45, 960 / big))), .01, .3), .05 * big, p, .8)
add(at("02_brothers", 41), step(1.3), .16, .2)

# ---------------------------------------------------------------- the Hoppers wake
t0 = T["03_grunts"]
for p in (-.7, -.1, .5):
    add(t0, env(chitter(3.4, 20) * np.linspace(.3, 1, int(3.4 * SR)), .1, .4), .15, p, .5)
for k in range(2, 11):
    add(at("03_grunts", k), env(noise(.4, 250, 1400) * np.exp(-tt(.4) * 9), .03, .1), .07, -.6 + k * .12, .6)
add(when(138), env(noise(.5, 60, 300), .3, .2), .20, -.1)
add(when(139), screech(1.05, 520, 760, 62, .55), .30, -.1, 1.3)
add(when(139), env(drive(tone(curve(1.0, (0, 80), (.3, 130), (1, 70)), shape="saw") * (.6 + .4 * np.sin(math.tau * 31 * tt(1.0))), 2), .05, .5), .16, -.1, .6)

# ---------------------------------------------------------------- the saw
t0 = T["04_sword"]
add(t0, braam((36.7, 55, 73.4), 1.7), .42, 0, .7)
add(t0 + .05, whoosh(.55, 120, 900), .16, .1)
for f, up in ((176, 75), (180, 95)):                    # two pulls that do not catch
    y = motor(curve(.17, (0, 22), (.07, up), (.17, 26)), .5)
    add(when(f), env(y, .01, .09), .26, .1)
d = T["05_track"] - when(183)
add(when(183), env(motor(curve(d, (0, 38), (.12, 150), (.30, 118), (.42, 172), (d, 150))), .02, .06), .33, .1)
add(when(188), step(1.25), .35, .05)

# ---------------------------------------------------------------- footfalls, as animated
cues = json.load(open(os.path.join(HERE, "cues.json")))
for shot, f, side, i, x, y, z in cues:
    if shot == "09_leap":
        continue
    pan, near = place(shot, f, x, y)
    if side == "bro":
        add(when(f), step(1.15 if i == 0 else rng.uniform(.9, 1.08)), .95 * near, pan, .3)
    elif side == "bro off":
        add(when(f), crunch(.12), .10 * near, pan)
    elif side == "gru":
        y_ = tick(rng.uniform(1300, 2400) / (1.5 if i == 0 else 1), .05)
        y_[:int(.04 * SR)] += .6 * crunch(.04, 500, 4000, 60)
        add(when(f), y_, .55 * near, pan, .4)
        add(when(f), thud(150, 70, .15, 30), (.5 if i == 0 else .22) * near, pan)
    else:
        add(when(f), crunch(.09, 900, 6000, 45), .20 * near, pan)

# the squad's saws and engines under the run
for shot, g, p in (("05_track", .17, .25), ("08a_visor", .10, .2), ("08c_blade", .42, -.1)):
    a, b = RANGES[shot]
    d = (b - a + 1) / FPS
    wob = 138 + 14 * np.sin(math.tau * 3 * tt(d)) + (np.linspace(0, 70, int(d * SR)) if shot == "08c_blade" else 0)
    add(at(shot), env(motor(wob), .012, .02), g, p, .15)
d = 60 / FPS
add(T["05_track"], env(motor(118 + 9 * np.sin(math.tau * 2.3 * tt(d) + 1), .6), .02, .02), .10, -.6)
add(T["05_track"], env(band(tone(55, d, "saw") + tone(82.7, d, "saw"), hi=300), .02, .02), .12)

# ---------------------------------------------------------------- the swarm
t0 = T["06_swarm"]
add(t0, env(chitter(2.0, 60) * np.interp(tt(2.0), [0, 1.3, 2], [.25, 1, .7]), .02, .05), .20, -.4)
add(t0, env(chitter(2.0, 60) * np.interp(tt(2.0), [0, 1.3, 2], [.25, 1, .7]), .02, .05), .20, .4)
for t, p, f in ((.12, -.3, 760), (.50, .5, 980), (.78, -.7, 1150), (1.10, .65, 900), (1.36, -.2, 1280)):
    add(t0 + t, screech(rng.uniform(.35, .5), f, f * .8, rng.uniform(70, 110)), .10 + .05 * t, p, .7)
for t, g in ((.72, .42), (1.25, .30), (1.58, .28)):       # each one that jumps the lens
    y = whoosh(.75, 160, 2400, .55)
    add(t0 + t - .40, y, g, 0, .3)
    flutter = noise(.5, 300, 2600) * (np.sin(math.tau * 44 * tt(.5)) > 0) * np.sin(math.pi * tt(.5) / .5) ** 2
    add(t0 + t - .25, flutter, g * .55, .1)

# ---------------------------------------------------------------- the quick cuts
t0 = T["08a_visor"]
add(t0, clank(520, .3, 14), .16, .1, .6)
add(t0, env(tone(curve(.36, (0, 300), (.36, 1250)), shape="saw"), .02, .05), .025)
add(at("08b_jaws", 1), screech(.36, 900, 620, 48, .35), .42, -.1, .5)
for k in range(5):
    add(at("08b_jaws", 1 + k * .7), tick(1500 + 300 * k), .28, .1)
add(at("08d_claw", 0), whoosh(.36, 300, 5200, .55), .42, 0, .3)
add(at("08d_claw", 4), env(tone(curve(.3, (0, 2600), (.3, 3900))) + .5 * tone(5230, .3), .02, .2), .035, .1, 1)
d = leap - t0
up = tt(d) / d
add(t0, (noise(d, 500, 8000) * .8 + tone(180 * 2 ** (2.2 * up)) + .5 * tone(181.7 * 2 ** (2.2 * up), shape="saw")) * up ** 2.2, .26)

# ---------------------------------------------------------------- the pulse: drums and low strings, 120 a minute
beat, k, t = .25, 0, T["05_track"]
while t < leap - .02:
    p = (t - T["05_track"]) / (leap - T["05_track"])
    hollow = T["07_top"] <= t < T["08a_visor"]
    strong = k % 4 == 0 or (k % 8 == 6)
    if strong or not hollow:
        add(t, drum(1, 1.0 if k % 8 == 0 else 1.25), (.46 if strong else .17) * (.75 + .4 * p) * (.85 if hollow else 1), -.12 if k % 2 else .1, .35)
    note = 73.4 * (1, 1, 1.189, 1, 1, 1.335, 1.26, 1)[k % 8]
    y = band(sum(tone(note * c, .22, "saw") for c in (.997, 1.003, 2.003)), hi=500 + 1500 * p) * np.exp(-tt(.22) * 11)
    add(t, env(y, .004, .03), .085 * (.6 if hollow else 1) * (.8 + .5 * p), .25 * (-1) ** k, .3)
    beat = .25 if t < T["08a_visor"] - .01 else .125
    t += beat
    k += 1
add(T["05_track"], braam((36.7, 55, 73.4), 2.2), .44, 0, .7)
add(T["06_swarm"], braam((34.6, 51.9, 69.3), 1.8, dark=700), .34, 0, .7)
add(T["07_top"], braam((29.1, 43.7, 58.3), 1.7, .06, 600), .48, 0, .9)
d = leap - T["05_track"]
pad = sum(tone(f * np.interp(tt(d), [0, 3, 4.6, d], [1, 1, 1.059, 1.26]) * c, shape="saw") for f in (146.8, 220) for c in (.995, 1.004))
add(T["05_track"], env(band(pad, hi=1300) * np.linspace(.15, 1, len(pad)) ** 1.5, .3, .02), .045, 0, .6)

# ---------------------------------------------------------------- slow motion
d = title - leap
add(leap, thud(70, 28, 1.0, 3), .55, 0, .5)
add(leap, env(tone(41.2, d) + .4 * tone(61.9, d), .05, .02), .20)
for s in (.12, .30, .58, .74):                         # a heartbeat
    add(leap + s, thud(62, 40, .2, 18), .42 if s in (.12, .58) else .28)
add(leap, env(band(motor(np.linspace(34, 46, int(.78 * SR)), .3), hi=520), .05, .05), .30, -.4)
add(leap, env(tone(3100, d) + tone(3117, d), .25, .02), .012)
add(when(403.4) - .55, whoosh(.72, 90, 1700, .80), .62, (-.5, .3), .2)
hit = when(404)
add(hit, clank(196, 1.2, 5) + .8 * clank(311, 1.2, 7), .52, .3, 1.0)
add(hit, thud(150, 40, .5, 8), .7, .25)
add(hit, noise(.08, 1200, 10000) * np.exp(-tt(.08) * 50), .5, .3)
d = title - hit
grind = motor(curve(d, (0, 150), (.05, 66), (.12, 92), (d, 74)), 1.6) + .8 * noise(d, 2600, 9500) * (.5 + .5 * np.sin(math.tau * 74 * tt(d)))
add(hit, env(grind, .004, .006), .46, .3, .2)
add(hit + .06, screech(d - .06, 1350, 980, 80, .2), .22, .5, .3)

# ---------------------------------------------------------------- title
d = END - title
t = tt(d)
add(title, drive(thud(120, 27, d, 1.5), 1.5), .95, 0, .4)
add(title, noise(d, 30, 4200) * np.exp(-t * 6), .55, 0, .8)
add(title, clank(98, d, 1.8), .16, 0, 1.0)
add(title, braam((36.7, 55, 73.4, 110), d, .02, 1100), .62, 0, .8)
for k, f in enumerate((587, 880, 1175, 1762)):
    add(title + .03 * k, env(tone(f, 2.6) + .3 * tone(f * 2.004, 2.6), .01, 1.5) * np.exp(-tt(2.6) * 1.7), .035, (-.6, .5, -.2, .7)[k], 1.4)
tag = title + 24 / FPS
add(tag, drum(1, .9), .55, 0, .7)
add(tag, clank(440, .6, 7), .08, .3, 1.2)
add(tag, env(chitter(.5, 40), .05, .3), .10, .6, .8)
add(tag, env(motor(curve(.45, (0, 60), (.15, 120), (.45, 55)), .7), .03, .25), .09, -.6, .6)
for s in (1.5, 2.5):
    add(title + s, beep(), .13, 0, 1.8)

# ---------------------------------------------------------------- mix
n = int(2.0 * SR)
for ch in (0, 1):                                       # open flat: a few late slaps and a thin tail
    ir = rng.standard_normal(n) * np.exp(-tt(2.0) * 3.0) * .0060
    for s, g in ((.031, .5), (.071 + .008 * ch, .4), (.127 - .011 * ch, .3), (.260, .18)):
        ir[int(s * SR)] += g
    ir = band(ir, 140, 4800)
    w = wet[ch].copy()
    a, b = int(leap * SR), int(title * SR)
    out = fftconvolve(w, ir)[:N]
    out[a:a + int(.06 * SR)] *= np.linspace(1, .35, int(.06 * SR))        # the cut to slow motion sucks the air out
    out[a + int(.06 * SR):b] *= .35
    dry[ch] += out
mix = np.stack([band(c, lo=32) for c in dry])
mix -= .42 * np.stack([band(c, hi=110, order=1) for c in mix])       # leave the lows room, small speakers lose them anyway
mix += .5 * np.stack([band(c, lo=1500, order=1) for c in mix])
ride = np.interp(np.arange(N) / SR, *zip(             # the arc of the piece, in decibels
    (0, 1), (T["02_brothers"], 1), (T["03_grunts"], -2), (T["04_sword"], -1), (T["05_track"], -1), (T["06_swarm"], 0), (T["07_top"] - .02, 0),
    (T["07_top"], -4), (T["08a_visor"] - .1, -2), (T["08a_visor"], 0), (leap - .02, 1), (leap, -4), (hit - .3, -3), (hit - .02, 0), (hit, 4), (title - .02, 3), (title, 3), (END, 2)))
mix *= 10 ** (ride / 20)
peak = np.abs(mix).max(0)                               # ease the loudest moments down together
slow = sosfilt(butter(1, 5, fs=SR, output="sos"), peak)
mix *= 1 / (1 + .8 * np.clip(slow - .30, 0, None))
mix *= LEVEL
over = np.abs(mix) > .6
mix[over] = np.sign(mix[over]) * (.6 + .28 * np.tanh((np.abs(mix[over]) - .6) / .28))
k = int(.35 * SR)
mix[:, -k:] *= np.linspace(1, 0, k) ** 1.4
mix[:, :int(.02 * SR)] *= np.linspace(0, 1, int(.02 * SR))
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((mix.T * 32767).astype("<i2").tobytes())
