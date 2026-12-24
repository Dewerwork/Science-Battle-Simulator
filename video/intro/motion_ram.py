"""The Ram: standing, the charge launch and the run.

Every pose goes through rig(): the body moves first, then each leg is solved
in 3D from the moving hip to a foot that is fixed on the ground, so hip roll,
hip yaw and sideways sway never drag a planted foot.
"""
import math

from mathutils import Euler, Matrix, Vector

from build_greybox import FPS, RANGES, STEP_BRO, V_BRO
from motion_core import *  # noqa: F403

L1, L2, ANK, HIP, WIDE = .47, .45, .13, 1.05, .185
STANCE = .30                               # share of a cycle each foot is down
LIT = (108, 82, 88, 94, 100)               # visor-on frames, as in build_greybox.act()
LATE = (0, 2, 3, 6, 4)                     # frames each Ram starts after the Sergeant


# ---------------------------------------------------------------- tools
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


def curve(f, *keys):
    """Smooth line through (frame, value) keys; flat at the ends, no overshoot."""
    if f <= keys[0][0]:
        return keys[0][1]
    d = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(keys, keys[1:])]
    m = [0] + [0 if a * b <= 0 else 2 * a * b / (a + b) for a, b in zip(d, d[1:])] + [0]
    for (a, va), (b, vb), ma, mb in zip(keys, keys[1:], m, m[1:]):
        if f <= b:
            u, h = (f - a) / (b - a), b - a
            return (1 + 2 * u) * (1 - u) ** 2 * va + u * (1 - u) ** 2 * h * ma + u * u * (3 - 2 * u) * vb + u * u * (u - 1) * h * mb
    return keys[-1][1]


def stride(u, a, b, h):
    """A foot in the air from (x, pitch) a to b, toe hanging, landing heel first."""
    (xa, za), (xb, zb) = tread(*a), tread(*b)
    k, up = smooth(0, 1, u), h * math.sin(math.pi * u ** .85) ** .9 if 0 < u < 1 else 0
    return xa + (xb - xa) * k, za + (zb - za) * k + up, a[1] + (b[1] - a[1]) * k + .5 * up


def rig(i, f, c):
    """Turn a body description into joint channels. Lengths are the figure's own
    metres, c["saw"] is the blade's angle in the world (0 level, positive tip down)."""
    sc, a = scale("bro", i), {}
    v = lambda f: .65 * math.sin(2.4 * f + i) + .35 * math.sin(4.1 * f + 2 * i)      # engine shake
    rev, (sx, sy), (r, p, y) = c.get("rev", 0), c.get("sway", (0, 0)), c["hip"]
    H = Euler((r, p, y)).to_matrix()
    for s, side in (("L", WIDE), ("R", -WIDE)):
        x, z, pitch = c["feet"][s]
        d = Vector((x, side, z)) - H @ Vector((0, side, 0)) - Vector((sx, sy, HIP + c["lift"]))
        ram_leg(a, s, (0, 0), (d.x, -math.hypot(d.y, d.z)), pitch)
        t, n, K = a["thigh" + s], a["thigh" + s] + a["shin" + s], Matrix.Rotation(math.atan2(d.y, -d.z), 3, "X")
        e = (H.inverted() @ K @ Matrix.Rotation(t, 3, "Y")).to_euler("XYZ", Euler((0, t, 0)))
        lean = 1 - smooth(1.05, 1.35, -t)          # a thigh swung up level needs no correction, and Euler angles flip there
        a["thigh" + s] = e.x * lean, t + (e.y - t) * lean, e.z * lean
        a["foot" + s] = tuple(((K @ Matrix.Rotation(n, 3, "Y")).inverted() @ Matrix.Rotation(pitch, 3, "Y")).to_euler("XYZ", Euler((0, pitch - n, 0))))
    a["hip"] = r, p, y
    r, p2, y = c["torso"]
    ul, fl, ur, fr = c["arms"]
    kick = c.get("kick", 0)                 # the wrist gives most, the shoulder least
    ur, fr = ur - .10 * kick + .004 * rev * v(f - 1), fr - .25 * kick + .008 * rev * v(f - 1)
    p2 += .0025 * rev * v(f - 2)
    a["torso"] = r, p2, y
    a["uarmL"], a["farmL"], a["uarmR"], a["farmR"] = (c.get("out", 0), ul, 0), fl, ur, fr
    a["weapon"] = .012 * rev * v(1.3 * f), c["saw"] - kick + .022 * rev * v(f) - (p + p2 + ur + fr), 0
    # loose armour: plates lift outward and clap back, the pack slams down late
    fl, fr = c.get("flap", (0, 0))
    a["padL"], a["padR"] = (fl, .2 * ul + .3 * fl, 0), (-fr, .2 * ur + .3 * fr, 0)
    a["padL@loc"] = a["padR@loc"] = 0, 0, c.get("drop", 0)
    a["pack"], a["pack@loc"] = c.get("pack", 0), (0, 0, .4 * c.get("drop", 0))
    a["weapon@loc"] = 0, 0, .003 * rev * v(f)
    a["root@loc"] = sx * sc + c.get("behind", 0), sy * sc, 0
    return c["lift"] * sc, a


# ---------------------------------------------------------------- standing
def ram_stand(i, f):
    """Two tonnes at rest: parks on one leg, crosses over, breathes. Shot 01 has
    two bigger stirrings; in shot 02 each Ram jolts as its visor lights."""
    T = f / FPS
    P = (3.4, 2.7, 3.0, 2.5, 3.2)[i]
    w = lambda f: math.tanh(1.8 * math.sin(math.tau * f / FPS / P + i * 1.9)) / math.tanh(1.8)
    breath = lambda f: math.sin(math.tau * .35 * f / FPS + i * 2.3)
    sway, bow, twist, roll, saw, clap = .10 * w(f), 0, .05 * math.sin(i * 2.3), 0, 0, 0
    ahead, lift = 0, -.062 - .018 * (1 - w(f) ** 2)

    amp, k = (1.4, (f - LIT[0]) * .75) if i == 0 else (1, f - LIT[i])      # power-on
    fist = -.14 * amp * curve(k, (-1, 0), (3, 1), (7, .8), (16, 0))
    lift += amp * curve(k, (-5, 0), (-1, -.030), (3, .026), (7, -.012), (11, .005), (15, 0))
    bow += amp * curve(k, (-5, 0), (-1, .06), (3, -.085), (7, .025), (11, -.01), (15, 0))
    clap += .10 * amp * curve(k, (0, 0), (3, 1), (5, 0), (7, .35), (9, 0))

    # one heavy re-plant of the right foot: (start, frames in the air, height, forward)
    f0, n, h, dx = {2: (102, 7, .16, .08), 3: (111, 7, .14, .08)}.get(i, (999, 1, 0, 0))
    foot = -.14 + (dx if f >= f0 + n else 0), 0
    if i == 2 and f < 72:
        f0, n, h, dx = 10, 9, .22, 0
    k = f - f0
    if -6 < k < n + 16:
        onto = curve(k, (-6, 0), (1, 1), (n - 1, 1), (n + 3, -.6), (n + 15, 0))      # off the foot, then onto it
        sway = sway * (1 - abs(onto)) + .10 * onto
        roll += h * .5 * curve(k, (-4, 0), (3, 1), (n, .4), (n + 2, -.6), (n + 12, 0))
        lift += -(.03 + .22 * h) * curve(k, (n - 2, 0), (n + 1.5, 1), (n + 4, .7), (n + 10, 0))
        saw -= h * curve(k, (0, 0), (n, 1), (n + 4, .15), (n + 8, .4), (n + 12, 0))
        clap += .5 * h * curve(k, (n, 0), (n + 2, 1), (n + 5, 0), (n + 7, .3), (n + 9, 0))
    if 0 < k < n:
        foot = -.14 + dx * smooth(0, 1, k / n), h * math.sin(math.pi * (k / n) ** .8)

    if i == 0 and f < 72:      # shot 01: leans in, lifts the saw, thuds it back
        ahead = .07 * curve(f, (42, 0), (50, 1), (60, 1), (70, 0))
        twist += .16 * curve(f, (42, 0), (51, 1), (56, 1), (61, -.2), (70, 0))
        bow += .05 * curve(f, (42, 0), (50, 1), (56, .2), (60, 1.6), (70, 0))
        saw -= .42 * curve(f, (43, 0), (52, 1), (55, 1), (59, -.05), (62, .12), (68, 0))
        lift -= .05 * curve(f, (56, 0), (60, 1), (70, 0))

    x, z = foot
    return {
        "lift": lift, "sway": (ahead, sway / scale("bro", i)),
        "hip": (.5 * sway, 0, 0),
        "torso": (-.065 * w(f - 4) - roll, .05 + .022 * breath(f) + bow, twist),
        "arms": [.10 + .011 * breath(f - 5), -.42 + .009 * breath(f - 8) + fist, .06 + .011 * breath(f - 5), -.40 + .009 * breath(f - 8) + .4 * fist],
        "saw": (.45 if i else .31) + .03 * breath(f - 6) + saw,
        "flap": (clap, clap), "feet": {"L": (.10, ANK + .005, 0), "R": (x, ANK + .005 + z, 1.2 * z)},
    }


# ---------------------------------------------------------------- the go
def ram_raise(c, f):
    """The Sergeant heaves the saw up: legs, then torso, shoulder, elbow, blade."""
    add = lambda *keys: curve(f, *keys)
    c["lift"] += add((169, 0), (172, -.055), (176, .028), (181, .01), (183, -.03), (187, 0))
    r, p, y = c["torso"]
    c["torso"] = (r + add((169, 0), (172, .06), (178, -.05), (185, 0)), p + add((169, 0), (172, .10), (178, -.13), (184, -.03), (187, 0)),
                  y + add((169, 0), (172, .05), (178, -.16), (184, -.04), (187, 0)))
    ul, fl, ur, fr = c["arms"]
    c["arms"] = [ul + add((174, 0), (180, .28), (187, 0)), fl + add((174, 0), (181, -.30), (187, 0)),
                 ur + add((169, 0), (172, .08), (180, -.37), (184, -.35)), fr + add((173, 0), (177, -.32), (181, -.80), (184, -.74), (187, -.75))]
    c["out"] = add((174, 0), (180, .12), (187, 0))
    c["saw"] = add((169, c["saw"]), (172, .355), (175, .24), (178, -.10), (182, -.45), (184, -.36), (187, -.42))
    c["kick"] = sum(k * math.exp(-(f - f0) / 3) for f0, k in ((177, .07), (183, .12)) if f >= f0)


def ram_go(i, f):
    """Coil, drive off planted feet, one heavy first step. Feet are solved in the
    world while the root runs ahead on stage()'s curve, delayed per figure."""
    c, k, sc = ram_stand(i, f), f - LATE[i], scale("bro", i)
    if i == 0:
        ram_raise(c, f)
    run = lambda q: 2.6 * max(0, (q - RANGES["04_sword"][0]) / FPS - .7) ** 2
    go, D, add = smooth(179, 187, k), run(k) / sc, lambda *keys: curve(k, *keys)
    c["behind"] = run(k) - run(f)

    x0, x1, x2 = c["feet"]["R"][0], .64, 1.44        # right steps first, then left
    peel = (add((184, 0), (188.5, .42)), add((190, 0), (197, .60)), add((198.5, 0), (204, .50)))
    if k < 188.5:
        right = *tread(x0, peel[0]), peel[0]
    elif k < 195:
        right = stride((k - 188.5) / 6.5, (x0, .42), (x1, -.22), .30)
    else:
        q = -.22 * max(0, 1 - (k - 195) / 1.5) + peel[2]
        right = *tread(x1, q), q
    left = (*tread(.10, peel[1]), peel[1]) if k < 197 else stride(min(1, (k - 197) / 7), (.10, .60), (x2, -.22), .34)
    c["feet"] = {s: (x - D, z, q) for s, (x, z, q) in (("R", right), ("L", left))}

    c["lift"] += add((179, 0), (186, -.10), (188, -.105), (193, .0), (195, -.03), (198, -.115), (202, -.02), (204, -.05))
    c["sway"] = 0, c["sway"][1] * (1 - go) + add((183, 0), (189, .05), (194, .02), (198, -.045), (202, -.01), (204, .02))
    c["hip"] = (c["hip"][0] * (1 - go) + add((186, 0), (190, .05), (194, .02), (198, -.08), (202, .0), (204, .04)), 0,
                add((180, 0), (187, -.07), (195, .12), (204, -.12)))
    r, p, y = c["torso"]
    c["torso"] = (r * (1 - go) + add((186, 0), (191, -.07), (195, 0), (199, .10), (204, -.03)),
                  p + add((180, 0), (187, .21), (189, .22), (194, .27), (198, .37), (202, .16), (204, .15)),
                  y * (1 - go) + add((180, 0), (187, .14), (196, -.20), (204, .18)))
    ul, fl, ur, fr = c["arms"]
    c["arms"] = [ul + add((180, 0), (188, .50), (197, -.50), (204, .55)), fl + add((181, 0), (189, -.45), (198, -.95), (204, -.60)),
                 ur * (1 - .8 * go) + add((180, 0), (188, -.05), (198, .30), (204, .02)),
                 fr + (-1.02 - fr) * go + add((190, 0), (199, .08), (204, 0))]
    saw = GAIT[i][4]
    c["saw"] += add((182, 0), (187, saw * .45 - c["saw"] if i else -.07), (194, saw - c["saw"] - .02), (199, saw - c["saw"] + .17), (204, saw - c["saw"] - .04))
    clap = add((186, 0), (191, .03), (195, .05), (197, .14), (200, .02), (202, .06), (204, .03))
    c["flap"] = tuple(x + clap for x in c["flap"])
    c["drop"] = add((186, 0), (194, .008), (198, -.028), (201, .008), (204, 0))
    c["pack"] = add((180, 0), (187, -.015), (194, -.02), (199, .045), (203, -.015))
    c["rev"] = add((175.5, 0), (177, .6), (180, .3), (185, 1))
    return rig(i, f, c)


# ---------------------------------------------------------------- the run
#       phase, cadence, impact depth, lean, saw angle, left arm swing, nod
GAIT = [(0, 1, 1, .21, -.62, .62, 1), (.37, .96, 1.15, .25, -.50, .50, 1.15), (.74, 1.04, .90, .18, -.74, .70, .85),
        (.11, .98, 1.20, .27, -.42, .45, 1.25), (.56, 1.05, 1.0, .22, -.66, .58, 1)]


def ram_run(t, i, f=0, rev=.35):
    """Two tonnes at a sprint: slaps down, sinks into the knee, hangs low for a
    frame, then shoves off. Everything loose arrives later than the pelvis."""
    phase, cad, deep, lean, saw, swing, nods = GAIT[i]
    p = STEP_BRO * cad * t + phase
    s = p % .5 / .5                         # 0..1 through one step, 0 = contact
    step = lambda *keys: loop(list(keys), s)[0]
    wave = lambda late: math.sin(math.tau * (p - late))       # +1 as the left foot drives back
    sweep = V_BRO / (STEP_BRO * cad) * STANCE / scale("bro", i)
    x0 = sweep * .42
    roll = lambda u: -.26 * max(0, 1 - u * 4.5) + .62 * max(0, (u - .5) / .5) ** 1.3
    (x1, z1), (xs, zs) = tread(x0 - sweep, roll(1)), tread(x0, roll(0))
    air = (x1, z1, .62), (x1 - .04, .46, 1.25), (-.12, .54, 1.05), (.36, .50, .30), (x0 + .10, .38, -.34), (xs, zs, -.26)
    feet = {}
    for n, o in (("L", 0), ("R", .5)):
        q = (p + o) % 1
        if q < STANCE:
            feet[n] = *tread(x0 - sweep * q / STANCE, roll(q / STANCE)), roll(q / STANCE)
        else:
            feet[n] = tuple(at([k[j] for k in air], (q - STANCE) / (1 - STANCE)) for j in range(3))
    dip = step((0, 0), (.20, .03), (.42, .16), (.62, .04), (.80, -.07)) * (1.25 if i else 1)
    flap = step((0, .05), (.22, .01), (.45, .10), (.68, .03), (.85, .06))
    down = 1 if p % 1 < .5 else 0           # left foot landed last
    r = .08 * wave(.02)
    return rig(i, f, {
        "feet": feet,
        "lift": -.115 + deep * step((0, 0), (.24, -.10), (.42, -.055), (.60, .045), (.80, .07)),
        "sway": (0, .035 * wave(.05)), "hip": (r, 0, .10 * wave(.02)),
        "torso": (-r - .07 * wave(.05), lean + nods * step((0, -.03), (.18, -.01), (.38, .075), (.60, .015), (.80, -.04)), -.24 * wave(.02)),
        # the free arm goes against the legs; the saw arm mostly holds its load steady
        "arms": [.05 - swing * wave(.06), -1.15 + .25 * wave(.10), .18 - .10 * wave(.06) + .3 * dip, -1.02 - .10 * wave(.10) + .5 * dip],
        "saw": saw + dip, "rev": rev, "flap": (flap * (1 + .3 * down), flap * (1.3 - .3 * down)),
        "drop": step((0, .004), (.26, -.012), (.44, -.026), (.66, .009), (.84, .010)),
        "pack": step((0, -.010), (.25, -.015), (.50, .040), (.72, -.020), (.88, .010)),
    })


def ram_shot(i, f, shot):
    """Any Ram on frame f, except the Sergeant in shot 09."""
    if shot in ("01_wide", "02_brothers", "03_grunts"):
        return rig(i, f, ram_stand(i, f))
    if shot == "04_sword":
        return ram_go(i, f)
    t = (f - RANGES["08a_visor" if shot.startswith("08") else shot][0]) / FPS
    if shot in ("09_leap", "10_title"):      # slow motion behind the leaders
        t = min(f, RANGES["09_leap"][1]) - RANGES["09_leap"][0]
        t = t / FPS * .3 + i * .1
    return ram_run(t, i, f, .60 if shot == "08c_blade" else .35)
