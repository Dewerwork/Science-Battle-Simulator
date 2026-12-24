"""The Ram: run, idle and the charge."""
import math

from build_greybox import FPS, RANGES, STEP_BRO, V_BRO
from motion_core import *  # noqa: F403

L1, L2, ANK = .47, .45, .13
STANCE = .26


def ram_leg(a, s, hip, foot, pitch, hips=0.0):
    k, ank = reach(hip, foot, L1, L2, lambda q: q[0] - .2 * q[1])
    down = heading((0, -1))
    t = wrap(heading((k[0] - hip[0], k[1] - hip[1])) - down)
    n = wrap(heading((ank[0] - k[0], ank[1] - k[1])) - down)
    a["thigh" + s], a["shin" + s], a["foot" + s] = t - hips, n - t, pitch - n


def tread(x, pitch):
    """Ankle position with the sole on the ground, rolling on toe or heel."""
    pivot = (.29, -.135) if pitch >= 0 else (-.15, -.135)
    q = turn(pivot, pitch)
    return x + pivot[0] - q[0], -q[1]


def ram_run(t, i, speed=V_BRO):
    """Heavy sprint: short hard contacts, a beat of flight after each."""
    sc = scale("bro", i)
    p = STEP_BRO * t + (.37 * i) % 1
    sweep = speed / STEP_BRO * STANCE / sc
    lift = -.105 - .045 * math.cos(4 * math.pi * (p - STANCE / 2))
    a = {}
    x0 = sweep * .44
    roll = lambda u: -.16 * max(0, 1 - u * 5) + .62 * max(0, (u - .55) / .45) ** 1.3
    (x1, z1), (xs, zs) = tread(x0 - sweep, roll(1)), tread(x0, roll(0))
    for s, o in (("L", 0), ("R", .5)):
        q = (p + o) % 1
        if q < STANCE:
            u = q / STANCE
            pitch = roll(u)
            foot = tread(x0 - sweep * u, pitch)
        else:
            u = (q - STANCE) / (1 - STANCE)
            x, z, pitch = (at([k[j] for k in ((x1, z1, .62), (x1 - .04, .52, 1.25), (-.12, .60, 1.05), (.36, .52, .30), (x0 + .10, .32, -.22), (xs, zs, -.16))], u) for j in range(3))
            foot = x, z
        ram_leg(a, s, (0, 1.05), (foot[0], foot[1] - lift), pitch)
    w = math.sin(math.tau * (p - .02))        # +1 as the left foot drives back
    bob = math.cos(4 * math.pi * (p - .16))
    a["hip"] = (0, 0, .10 * w)
    a["torso"] = (.045 * w, .20 + .035 * bob, -.24 * w)
    a["uarmL"], a["farmL"] = (.0, .15 + .62 * w, 0), -1.15 - .25 * w
    a["uarmR"], a["farmR"] = (.0, .25 - .34 * w, 0), -1.02 + .14 * w
    a["weapon"] = -.62 + .07 * bob - (.20 + a["uarmR"][1] + a["farmR"])
    return lift * sc, a


def ram_idle(t, i, sword=0.0):
    b = .012 * math.sin(t * 1.6 + i * 1.7)
    a = {"torso": (0, .05 + b, .05 * math.sin(i * 2.3)), "uarmL": .10, "farmL": -.42, "uarmR": .06 - .35 * sword, "farmR": -.40 - .75 * sword}
    lift = -.035
    for s, x in (("L", .10), ("R", -.14)):
        ram_leg(a, s, (0, 1.05), (x, ANK - lift), 0)
    a["weapon"] = (.50 if i else .33) * (1 - sword) - .42 * sword - (a["torso"][1] + a["uarmR"] + a["farmR"])
    return lift * scale("bro", i), a


def ram_shot(i, f, shot):
    """Any Ram on frame f, except the Sergeant in shot 09."""
    t = (f - RANGES[shot][0]) / FPS
    T = f / FPS
    if shot in ("01_wide", "02_brothers", "03_grunts"):
        return ram_idle(T, i)
    if shot == "04_sword":
        go = smooth(.7, 1.25, t)
        lift = smooth(0, .35, t) if i == 0 else 0
        z, a = mix(ram_idle(T, i, lift), ram_run(max(0, t - .7) * .7, i), go)
        if i == 0:          # shakes as it revs
            x, y, w = a["weapon"]
            a["weapon"] = x, y + .030 * math.sin(f * 2.4) * smooth(.3, .5, t), w
        return z, a
    if shot.startswith("08"):
        t = (f - RANGES["08a_visor"][0]) / FPS
    if shot in ("09_leap", "10_title"):      # slow motion behind the leaders
        t = min(f, RANGES["09_leap"][1]) - RANGES["09_leap"][0]
        t = t / FPS * .3 + i * .1
    return ram_run(t, i)
