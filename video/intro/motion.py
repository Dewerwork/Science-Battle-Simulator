"""How the Ram and the Hopper move inside the locked timing.

pose(side, i, f) returns (lift in metres, {part: angle or (x, y, z)}). Where
each figure is on frame f still comes from build_greybox.stage(). Feet are
solved, not guessed: a planted foot travels back at exactly the run speed.
"""
import math

import build_greybox as G
from build_greybox import FPS, RANGES, STEP_BRO, V_BRO, V_GRUNT, smooth
from forge import at, linear
from hopper3d import ANKLE as H_ANKLE, ELB, HIP as H_HIP, KNEE as H_KNEE, MID, SHO, TOE, WRI

BRO_SCALE, SGT_SCALE = 1.15, 1.24
GRUNT_SCALE, ALPHA_SCALE = 1.05, 1.47
# wider than the grey-box: a Ram is two metres across the shoulders
BRO_FORM = [(0, 0), (1.9, 1.75), (2.4, -1.65), (4.2, .25), (4.6, 2.9)]
GRUNT_FORM = [(0, 0), (1.7, -1.75), (2.1, 1.65), (3.4, -3.3), (3.3, -.1), (3.8, 3.2), (4.8, -1.8), (5.2, 1.6), (6.5, -3.2), (6.4, 0)]
HOP = 1.6                # bounds per second
SIZE = [.97, .97, 1.05, .94, 1.02, 1.0, 1.06, .95, 1.03, .98]


def scale(side, i):
    if side == "bro":
        return BRO_SCALE if i else SGT_SCALE
    return GRUNT_SCALE * SIZE[i] if i else ALPHA_SCALE


# ---------------------------------------------------------------- limb solving
# 2D vectors are (x, z). heading() grows with a positive turn about Y.
def heading(v):
    return math.atan2(v[0], v[1])


def turn(v, a):
    c, s = math.cos(a), math.sin(a)
    return v[0] * c + v[1] * s, -v[0] * s + v[1] * c


def wrap(a):
    return (a + math.pi) % math.tau - math.pi


def reach(hip, goal, l1, l2, pick):
    """Knee position for a two-bone limb; pick chooses between the two answers."""
    dx, dz = goal[0] - hip[0], goal[1] - hip[1]
    d = max(1e-4, math.hypot(dx, dz))
    ux, uz = dx / d, dz / d
    d = min(max(d, abs(l1 - l2) + .01), l1 + l2 - .004)
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = math.sqrt(max(0, l1 * l1 - a * a))
    k = max([(hip[0] + ux * a + s * uz * h, hip[1] + uz * a - s * ux * h) for s in (1, -1)], key=pick)
    return k, (hip[0] + ux * d, hip[1] + uz * d)


def loop(keys, p):
    """Smooth closed curve through (time, x, z ...) keys, times 0..1 ascending."""
    K = [(k[0] - 1, *k[1:]) for k in keys[-2:]] + keys + [(k[0] + 1, *k[1:]) for k in keys[:2]]
    p %= 1
    for a, b, c, d in zip(K, K[1:], K[2:], K[3:]):
        if b[0] <= p <= c[0]:
            f = (p - b[0]) / (c[0] - b[0])
            out = []
            for j in range(1, len(b)):
                m0 = (c[j] - a[j]) / (c[0] - a[0]) * (c[0] - b[0])
                m1 = (d[j] - b[j]) / (d[0] - b[0]) * (c[0] - b[0])
                out.append((2 * f ** 3 - 3 * f * f + 1) * b[j] + (f ** 3 - 2 * f * f + f) * m0 + (3 * f * f - 2 * f ** 3) * c[j] + (f ** 3 - f * f) * m1)
            return out
    raise ValueError(p)


# ---------------------------------------------------------------- the Ram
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


def mix(a, b, k):
    v = lambda q: q if isinstance(q, tuple) else (0, q, 0)
    keys = {*a[1], *b[1]}
    return a[0] * (1 - k) + b[0] * k, {n: tuple(x * (1 - k) + y * k for x, y in zip(v(a[1].get(n, 0)), v(b[1].get(n, 0)))) for n in keys}


def ram_leap(u):
    """The Sergeant in the air: an overhead slash. The saw is wound up behind
    the shoulder, comes over the top and chops down; its edge lands, not its point."""
    e = smooth(.30, 1.12, u) / smooth(.30, 1.12, 1)       # hold, then swing through the cut
    wind = .22 * math.sin(math.pi * min(1, u / .45))      # last bit of wind-up
    a = {"torso": (.08 - .12 * e, -.16 + .44 * e - .3 * wind, -.42 + .72 * e), "hip": (0, 0, -.20 + .28 * e)}
    ram_leg(a, "R", (0, 1.05), (.34 - .20 * e, .62 - .10 * e), .15)
    ram_leg(a, "L", (0, 1.05), (-.55 + .12 * e, .50), .95)
    a["uarmL"], a["farmL"] = (0, -1.15 + 1.75 * e, 0), -.55 - .40 * e      # points, then whips back
    lean = a["torso"][1]
    # directions in the world: arm 0 hangs down, saw 0 points ahead, negative is up
    upper, fore, saw = -2.05 + .25 * e, -3.75 + 1.95 * e, -2.55 - wind + 2.85 * e
    a["uarmR"], a["farmR"], a["weapon"] = (-.12, upper - lean, 0), fore - upper, saw - fore
    return 0, a


# ---------------------------------------------------------------- the Hopper
def flat(v):
    return v.x, v.z


H0, K0, A0, T0 = map(flat, (H_HIP, H_KNEE, H_ANKLE, TOE))
sub = lambda a, b: (a[0] - b[0], a[1] - b[1])
THIGH, SHIN, FOOT = sub(K0, H0), sub(A0, K0), sub(T0, A0)
M0, M1, M4 = flat(MID[0]), flat(MID[1]), flat(MID[4])
MUP, MLOW = sub(M1, M0), sub(M4, M1)
PIV = (0, 1.0)
S0, E0, W0 = map(flat, (SHO, ELB, WRI))
BLADE = [(.94, -.48), (.86, -.20), (.58, .10)]      # tip and belly, from the wrist


def hop_legs(a, body, toes, feet, mids):
    """toes, mids: goals in the figure's own space; feet: pitch of each hind foot."""
    def carried(p):
        q = turn(sub(p, PIV), body)
        return q[0] + PIV[0], q[1] + PIV[1]
    for s, toe, pitch in zip("LR", toes, feet):
        hip = carried(H0)
        goal = sub(toe, turn(FOOT, pitch))
        k, ank = reach(hip, goal, math.hypot(*THIGH), math.hypot(*SHIN), lambda q: q[1] - .8 * q[0])
        t = wrap(heading(sub(k, hip)) - heading(THIGH))
        n = wrap(heading(sub(ank, k)) - heading(SHIN))
        a["thigh" + s], a["shin" + s], a["foot" + s] = wrap(t - body), wrap(n - t), wrap(pitch - n)
    for s, tip in zip("LR", mids):
        hip = carried(M0)
        k, end = reach(hip, tip, math.hypot(*MUP), math.hypot(*MLOW), lambda q: -q[0])
        t = wrap(heading(sub(k, hip)) - heading(MUP))
        n = wrap(heading(sub(end, k)) - heading(MLOW))
        a["fleg" + s], a["fshin" + s] = wrap(t - body), wrap(n - t)


def clear(a, body, lift, sc):
    """Keep blade tips out of the ground by opening the wrist."""
    for s in "LR":
        hip = turn(sub(S0, PIV), body)
        th = body + a["uarm" + s]
        e = turn(sub(E0, S0), th)
        w = turn(sub(W0, E0), th + a["farm" + s])
        z = PIV[1] + hip[1] + e[1] + w[1] + lift / sc
        for _ in range(60):
            c = th + a["farm" + s] + a["claw" + s]
            if min(z + turn(b, c)[1] for b in BLADE) > .07:
                break
            a["claw" + s] -= .04


MIDS = .13               # and with the middle feet down
PUSH = .34                # part of the cycle with the hind feet down


def hop_run(t, i, speed=V_GRUNT, fly=None):
    """One bound per cycle. fly = (seconds since take-off, length) fits in one long leap."""
    sc = scale("gru", i)
    rate = HOP * (1 + .05 * math.sin(i * 5.3))
    p = (rate * t + i * .381) % 1
    airborne = False
    if fly is not None:       # line the bounds up with the long leap: seconds since take-off, its length
        since, last = fly
        airborne = 0 <= since < last
        p = PUSH + (since * rate if since < 0 else (1 - PUSH) * since / last if airborne else 1 - PUSH + (since - last) * rate)
        p %= 1
    sweep = speed / rate * PUSH / sc
    x0 = -.26              # planted behind the hip, so the leg never over-folds
    msw = speed / rate * MIDS / sc

    def trunk(p):
        """Lift and pitch of the body at any point of the cycle."""
        p %= 1
        air = max(0, (p - PUSH) / (1 - PUSH))
        z = .50 * 4 * air * (1 - air) if p >= PUSH else -.15 * math.sin(math.pi * p / PUSH) ** 1.2
        return z, loop([(0, .16), (.14, .02), (PUSH, -.36), (.62, -.10), (.86, .20)], p)[0]

    def planted(kind, u, lag):
        """Joint angles with the foot on the ground, u through its contact."""
        z, b = trunk((u * PUSH if kind == "hind" else u * MIDS - .10) + lag)
        g, out = -z / sc, {}
        w = .5 * max(0, u - .6) / .4
        toe = (x0 - sweep * u, T0[1] + g + .20 * math.sin(w)) if kind == "hind" else (T0[0], T0[1])
        tip = (.52 - msw * u, g + .015) if kind == "mid" else M4
        hop_legs(out, b, (toe, toe), (w, w), (tip, tip))
        return [out[k] for k in (("thighL", "shinL", "footL") if kind == "hind" else ("flegL", "fshinL"))]

    if fly is None or not airborne:
        lift, body = trunk(p)
    else:
        lift, body = 0, trunk(p)[1]
    hi = 4 * max(0, (p - PUSH) / (1 - PUSH)) * (1 - max(0, (p - PUSH) / (1 - PUSH)))
    a = {"body": (.05 * math.sin(i + t * 3), body, 0)}
    for s, l1, l2 in (("L", 0, 0), ("R", .035, .05)):
        for kind, q, n, lag, names, mid in (("hind", (p - l1) % 1, PUSH, l1, ("thigh", "shin", "foot"), ((-.45, 1.25, .45), (-.30, .45, .30))),
                                            ("mid", (p + .10 - l2) % 1, MIDS, l2, ("fleg", "fshin"), ((.85, -1.25), (.10, -.95)))):
            if q < n:
                v = planted(kind, q / n, lag)
            else:           # in the air: trail, tuck, reach
                u = (q - n) / (1 - n)
                v = [at(list(c), u) for c in zip(planted(kind, .999, lag), *mid, planted(kind, 0, lag))]
            for k, r in zip(names, v):
                a[k + s] = r
        hip = turn(sub(M0, PIV), body)      # fold a middle leg that would dip underground
        for _ in range(80):
            th = body + a["fleg" + s]
            if (PIV[1] + hip[1] + turn(MUP, th)[1] + turn(MLOW, th + a["fshin" + s])[1]) * sc + lift > .012 or airborne:
                break
            a["fleg" + s] -= .012
            a["fshin" + s] -= .012
    for s, lag in (("L", 0), ("R", .06)):    # blades thrown up in flight, driven down on landing
        ua, fa, cl = loop([(0, -.12, -.05, .05), (.16, -.05, .0, .05), (PUSH, -.40, -.25, .05), (.60, -1.00, -.45, .30), (.84, -.55, -.10, -.05)], p - lag)
        a["uarm" + s], a["farm" + s], a["claw" + s] = ua, fa, cl
    a["head"] = -.75 * body + .05 * math.sin(t * 9 + i)
    j = .16 + .12 * math.sin(t * 11 + i * 2)
    a["jawL"], a["jawR"] = (0, 0, j), (0, 0, -j)
    a["tail"] = .10 - .42 * hi + .22 * (p < PUSH) * math.sin(math.pi * p / PUSH)
    for s, y in (("L", 1), ("R", -1)):
        a["feeler" + s] = (.08 * y * math.sin(t * 8 + i), -.22 - .20 * math.sin(math.tau * p - .8), 0)
    if not airborne:
        clear(a, body, lift, sc)
    return lift, a


def hop_idle(t, i, rise=0.0):
    """Crouched and twitching; the Alpha rears with rise."""
    sc = scale("gru", i)
    beat = math.sin(t * 1.3 + i) > .2
    tw = .035 * math.sin(t * 7 + i * 2.1) * beat
    lift = -.17 + .012 * math.sin(t * 2.1 + i) + .17 * rise
    body = .05 - .54 * rise + tw * .5
    a = {"body": (0, body, .06 * math.sin(i * 1.9 + t * .5)), "head": .10 + .38 * rise - tw * 2}
    floor = -lift
    mids = [(M4[0] + .06, floor), (M4[0] - .10, floor)]
    mids = [(x + .30 * rise, z + (.62 - .18 * k) * rise) for k, (x, z) in enumerate(mids)]
    hop_legs(a, body, [(T0[0] + .05, T0[1] + floor), (T0[0] - .10, T0[1] + floor)], (0, 0), mids)
    for s, y in (("L", 1), ("R", -1)):
        g = .05 * math.sin(t * 5 + i * 3 + y) * beat
        a["uarm" + s] = .10 - .74 * rise + g
        a["farm" + s] = .10 - .25 * rise
        a["claw" + s] = .02 + .30 * rise + g
        j = .06 + .05 * math.sin(t * 6 + i) * beat + .50 * rise
        a["jaw" + s] = (0, 0, y * j)
        a["feeler" + s] = (.10 * math.sin(t * 2.3 + i + y), .10 * math.sin(t * 1.7 + i * 2 + y) - .15 * rise, 0)
    clear(a, body, lift * sc, sc)
    a["tail"] = -.18 + .35 * rise + tw
    return lift * sc, a


def hop_leap(u):
    """The Alpha at the clash: stretched out, blades coming over the top."""
    e = smooth(0, 1, u)
    body = -.42 + .20 * e
    a = {"body": (0, body, 0), "head": .34, "tail": -.30 - .10 * e}
    hop_legs(a, body, [(-1.75 + .10 * e, .02), (-1.60 + .10 * e, .16)], (1.05, .95), [(-.20, .42), (.10, .36)])
    for s, y in (("L", 1), ("R", -1)):
        a["uarm" + s] = -1.45 + (.45 if y < 0 else .15) * e
        a["farm" + s] = -.55 + .20 * e
        a["claw" + s] = -.05 + .45 * e
        a["jaw" + s] = (0, 0, y * (.45 + .12 * e))
        a["feeler" + s] = (.10 * y, -.35, 0)
    return 0, a


# ---------------------------------------------------------------- by shot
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
