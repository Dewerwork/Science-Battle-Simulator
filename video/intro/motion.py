"""How the Ram and the Hopper move inside the locked timing.

pose(side, i, f) returns (lift in metres, channels). Channels:
  "part"      angle about Y, or (x, y, z)
  "part@loc"  slide of the joint from its rest place, in the figure's own metres
  "root"      whole-figure roll, pitch, yaw;  "root@loc" shift in world metres
Where each figure is on frame f comes from build_greybox.stage(). Feet are
solved, not guessed: a planted foot travels back at exactly the run speed.
The cycles live in motion_ram, motion_hopper and motion_clash; this file picks
one per shot. Chain teeth, cloth and other moving details are in detail.py.
"""
import math

from build_greybox import FPS, RANGES, V_GRUNT, smooth
from motion_clash import hop_leap, ram_leap
from motion_core import BRO_FORM, GRUNT_FORM, mix, scale, wrap  # noqa: F401
from motion_hopper import hop_idle, hop_run
from motion_ram import ram_idle, ram_run


def cheat(side, i, f):
    """Nudge a leader (x, z) in a close-up whose feet are out of frame, so the
    locked camera finds the part it was aimed at."""
    if i == 0 and side == "bro" and RANGES["08a_visor"][0] <= f <= RANGES["08a_visor"][1]:
        return -.42, .38
    return 0, 0


def pose(side, i, f):
    shot = next(s for s, (a, b) in RANGES.items() if a <= f <= b)
    t = (f - RANGES[shot][0]) / FPS
    T = f / FPS
    lead, bro = i == 0, side == "bro"
    if shot in ("01_wide", "02_brothers", "03_grunts"):
        if bro:
            return ram_idle(T, i)
        return hop_idle(T, i, smooth(.75, 1.55, t) if lead and shot == "03_grunts" else 0)
    if shot == "04_sword":
        if not bro:
            return hop_idle(T, i, 1 if lead else 0)
        go = smooth(.7, 1.25, t)
        lift = smooth(0, .35, t) if lead else 0
        z, a = mix(ram_idle(T, i, lift), ram_run(max(0, t - .7) * .7, i), go)
        if lead:          # shakes as it revs
            x, y, w = a["weapon"]
            a["weapon"] = x, y + .030 * math.sin(f * 2.4) * smooth(.3, .5, t), w
        return z, a
    if shot.startswith("08"):
        t = (f - RANGES["08a_visor"][0]) / FPS
    if shot in ("09_leap", "10_title"):
        n = RANGES["09_leap"][1] - RANGES["09_leap"][0]
        u = min(1, (f - RANGES["09_leap"][0]) / n)
        if lead:
            return ram_leap(u) if bro else hop_leap(u)
        t = u * n / FPS * .3 + i * .1
    if bro:
        return ram_run(t, i)
    fly = None
    if shot == "06_swarm":
        back, y = GRUNT_FORM[i]
        if abs(y) < .5:
            fly = t - (5.3 + back) / V_GRUNT, 8 / V_GRUNT
    if shot == "08b_jaws" and lead:      # hold the bound where the face fills the lens
        t = 15 / FPS + (t - 15 / FPS) * .25
    z, a = hop_run(t, i, fly=fly)
    if shot == "08b_jaws" and lead:
        j = .10 + .75 * smooth(0, 6, f - RANGES[shot][0])
        a["jawL"], a["jawR"] = (0, 0, j), (0, 0, -j)
        a["head"] -= .22
        for s in "LR":
            a["uarm" + s], a["farm" + s] = -1.25, -.75
    if shot == "08d_claw" and lead:      # one clean slash across the lens
        k = smooth(0, 1, (f - RANGES[shot][0]) / 8)
        for s, lag in (("R", 0), ("L", .25)):
            q = max(0, k - lag)
            a["uarm" + s], a["farm" + s], a["claw" + s] = -1.25 + 1.20 * q, -.50 + .35 * q, .05 + .20 * q
    return z, a
