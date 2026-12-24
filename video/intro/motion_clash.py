"""The leaders in the quick cuts of shot 08, and meeting in the air in shot 09."""
import math

from build_greybox import FPS, RANGES
from motion_core import *  # noqa: F403
from motion_hopper import hop_legs, hop_run
from motion_ram import ram_leg

LEAP = RANGES["09_leap"]


def track(times, vals, t):
    """Value at t on a curve through the keys that never overshoots them:
    flat at every turning point, so a hold is a hold and a hit is a hit."""
    if t <= times[0] or t >= times[-1]:
        return vals[0 if t <= times[0] else -1]
    k = next(j for j in range(len(times) - 1) if t < times[j + 1])
    s = [(b - a) / (q - p) for a, b, p, q in zip(vals, vals[1:], times, times[1:])]
    m = [s[0], *(2 * a * b / (a + b) if a * b > 0 else 0 for a, b in zip(s, s[1:])), s[-1]]
    h = times[k + 1] - times[k]
    x = (t - times[k]) / h
    return ((2 * x ** 3 - 3 * x * x + 1) * vals[k] + (x ** 3 - 2 * x * x + x) * h * m[k]
            + (3 * x * x - 2 * x ** 3) * vals[k + 1] + (x ** 3 - x * x) * h * m[k + 1])


def keyed(t, *pairs):
    return track(*zip(*pairs), t)


def shudder(f):
    """The saw's engine, -1..1. Fed to the blade now and to the arm a frame later."""
    return .65 * math.sin(2.4 * f) + .35 * math.sin(4.1 * f)


def ram_leap(u):
    """The Sergeant in the air: an overhead slash. Coil, then hips, chest, arm and
    saw unwind in that order; the edge lands on 404, sticks, and grinds down."""
    f = LEAP[0] + u * (LEAP[1] - LEAP[0])
    #         coil ............  whip .........  hit  stuck ....  grind
    k = lambda *v: track((385, 391, 396, 398, 400, 402, 404, 405, 406, 408), v, f)
    lean = k(-.16, -.26, -.32, -.30, -.14, .10, .30, .34, .38, .46)
    a = {
        "root@loc": (k(-.04, -.04, 0, .06, .20, .48, .80, .84, .87, .92), k(0, 0, 0, 0, 0, -.04, -.10, -.11, -.12, -.12),
                     k(-.05, .06, .13, .16, .16, .10, -.02, -.05, -.11, -.36)),
        "hip": (0, 0, k(-.18, -.24, -.26, -.14, .06, .12, .13, .13, .13, .13)),
        "torso": (k(.08, .11, .12, .11, .06, 0, -.04, -.05, -.06, -.07), lean,
                  k(-.36, -.42, -.44, -.44, -.28, -.02, .05, .05, .04, .02)),
        # the free arm reaches for the target, then rips back as the counterweight
        "uarmL": (0, k(-1.15, -1.30, -1.38, -1.25, -.60, .15, .50, .58, .62, .60), 0),
        "farmL": k(-.55, -.42, -.38, -.45, -.80, -1.05, -1.15, -1.15, -1.10, -1.00),
    }
    # knees tuck in the coil, kick down with the cut and jolt up on the hit
    ram_leg(a, "R", (0, 1.05), (k(.34, .40, .42, .40, .32, .24, .16, .13, .08, 0), k(.62, .68, .72, .72, .64, .50, .38, .40, .44, .42)),
            k(.15, .10, .05, .05, .15, .30, .40, .45, .50, .55))
    ram_leg(a, "L", (0, 1.05), (k(-.55, -.62, -.66, -.66, -.58, -.46, -.34, -.28, -.20, -.10), k(.50, .56, .60, .60, .56, .46, .36, .38, .42, .40)),
            k(.95, 1.10, 1.20, 1.20, 1.10, .95, .85, .85, .80, .70))
    # directions in the world: arm 0 hangs down, saw 0 points ahead, negative is up.
    # The saw must stay above 0, or the point drops and the slash turns into a stab.
    bite = track((385, 403, 405, 408), (.006, .006, .030, .022), f)
    upper = k(-2.05, -2.20, -2.30, -2.34, -2.40, -2.30, -2.02, -1.96, -1.88, -1.50)
    fore = k(-3.75, -3.90, -4.00, -3.98, -3.55, -2.70, -1.95, -1.88, -1.80, -1.42) + .4 * bite * shudder(f - 1)
    saw = k(-2.42, -2.56, -2.66, -2.68, -2.45, -1.55, -.52, -.42, -.36, -.14) + bite * shudder(f)
    a["uarmR"], a["farmR"], a["weapon"] = (-.12, upper - lean, 0), fore - upper, saw - fore
    return 0, a


def hop_leap(u):
    """The Alpha at the clash: stretched out, blades coming over the top, until the
    saw beats the near blade back on 404 and drives the whole front end down."""
    e = smooth(0, 1, u)
    f = LEAP[0] + u * (LEAP[1] - LEAP[0])
    k = lambda *v, lag=0: track((404, 405, 406, 407, 408), v, f - lag)
    rear = track((385, 393, 398, 404), (0, -.14, -.12, .10), f)      # its own strike, begun too late
    body = -.42 + .20 * e + .5 * rear + k(0, .10, .22, .30, .36)
    a = {
        "root@loc": (k(0, .05, .12, .17, .21), 0, -k(0, .06, .18, .32, .48)),
        "body": (k(0, .05, .10, .13, .15), body, 0),
        "head": .34 - .6 * rear + k(0, .12, .24, .30, .28),
        "tail": -.30 - .10 * e - k(0, 0, .12, .28, .42),
    }
    kick = lambda lag: k(0, .04, .12, .22, .30, lag=lag)      # hind legs fold round the hit
    hop_legs(a, body, [(-1.75 + .10 * e + kick(0), .02), (-1.60 + .10 * e + kick(1), .16)], (1.05, .95), [(-.20, .42), (.10, .36)])
    for s, y, hit in (("L", 1, 1), ("R", -1, .35)):           # L is the blade on the camera side
        a["uarm" + s] = -1.45 + (.45 if y < 0 else .15) * e + rear + hit * k(0, -.30, -.55, -.68, -.74)
        a["farm" + s] = -.55 + .20 * e + hit * k(0, -.05, -.20, -.32, -.38)
        a["claw" + s] = -.05 + .45 * e + hit * k(0, 0, -.25, -.45, -.55)
        a["jaw" + s] = (0, 0, y * (.45 + .12 * e + k(0, .10, .28, .38, .42)))
        a["feeler" + s] = (.10 * y, -.35 + k(0, -.05, -.30, -.60, -.75), 0)
    return 0, a


def closeup(side, i, f, shot, z, a):
    """Acting laid over the run cycle for the leaders' close-ups. Arms, head and
    saw are aimed in the world, so they hold whatever the run beneath them does."""
    if i:
        return z, a
    o = f - RANGES[shot][0]
    pitch = lambda q: q[1] if isinstance(q, tuple) else q
    if side == "bro" and shot == "08c_blade":      # sinks a little, then hoists the saw
        upper = keyed(o, (0, .27), (3, .36), (8, .12))
        fore = keyed(o, (0, -.62), (3, -.54), (8, -.84)) + .005 * shudder(f - 1)
        saw = keyed(o, (0, -.52), (4, -.44), (8, -.80)) + .013 * shudder(f)      # the heavy end comes last
        a["uarmR"], a["farmR"], a["weapon"] = (0, upper - pitch(a["torso"]), 0), fore - upper, saw - fore
    if side == "gru" and shot == "08b_jaws":       # clamp, scream, tremble
        real = hop_run((f - RANGES["08a_visor"][0]) / FPS, i)[1]
        # the face is held in slow time, the legs and tail are not
        a.update({n: q for n, q in real.items() if n.startswith(("thigh", "shin", "foot", "fleg", "fshin", "tail"))})
        x, body, w = a["body"]
        a["body"] = x, body + keyed(o, (5, 0), (6, .05), (8, 0)), w
        a["head"] = keyed(o, (0, -.20), (2, -.08), (5, -.32), (6, -.24), (8, -.26)) - body
        j = keyed(o, (0, .10), (2, .02), (5, .92), (6.5, .80), (8, .85)) + .03 * math.sin(2.6 * f) * (o >= 5)
        a["jawL"], a["jawR"] = (0, 0, j), (0, 0, -j)
        for s, lag in (("L", 0), ("R", 1)):
            a["uarm" + s] = keyed(o - lag, (0, -1.05), (2, -1.02), (5, -1.22), (7, -1.10)) - body
            a["farm" + s] = keyed(o - lag, (2, -.75), (5, -.88), (7, -.78))
    if side == "gru" and shot == "08d_claw":       # rears back, one slash across the lens, recoils
        x, body, w = a["body"]
        push = keyed(o, (0, 0), (2, -.10), (5, .14), (8, .08))
        a["body"] = x, body + push, w
        a["head"] = pitch(a["head"]) - .6 * push
        z = .38 + .35 * z           # the landing would drop the face out of this tight frame; feet are not in it
        for s, lag in (("R", 0), ("L", 1)):
            q = o - lag
            a["uarm" + s] = keyed(q, (0, -1.10), (2, -1.32), (4, -.74), (5.5, -.46), (7, -.54), (8, -.62)) - body - push
            a["farm" + s] = keyed(q, (0, -.50), (2.5, -.70), (4.5, -.38), (6, -.12), (8, -.20))
            a["claw" + s] = keyed(q, (0, .05), (3, -.30), (5, .02), (6.5, .34), (8, .20))
    return z, a
