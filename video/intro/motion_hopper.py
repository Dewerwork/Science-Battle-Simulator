"""The Hopper: bound, long leap, idle and the Alpha rearing."""
import math

from build_greybox import FPS, RANGES, V_GRUNT
from hopper3d import ANKLE as H_ANKLE, ELB, HIP as H_HIP, KNEE as H_KNEE, MID, SHO, TOE, WRI
from motion_core import *  # noqa: F403

HOP = 1.6                # bounds per second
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


def hop_shot(i, f, shot):
    """Any Hopper on frame f, except the Alpha in shot 09."""
    t = (f - RANGES[shot][0]) / FPS
    T = f / FPS
    if shot in ("01_wide", "02_brothers", "03_grunts"):
        return hop_idle(T, i, smooth(.75, 1.55, t) if i == 0 and shot == "03_grunts" else 0)
    if shot == "04_sword":
        return hop_idle(T, i, 1 if i == 0 else 0)
    if shot.startswith("08"):
        t = (f - RANGES["08a_visor"][0]) / FPS
    if shot in ("09_leap", "10_title"):      # slow motion behind the leaders
        t = min(f, RANGES["09_leap"][1]) - RANGES["09_leap"][0]
        t = t / FPS * .3 + i * .1
    fly = None
    if shot == "06_swarm":
        back, y = GRUNT_FORM[i]
        if abs(y) < .5:
            fly = t - (5.3 + back) / V_GRUNT, 8 / V_GRUNT
    if shot == "08b_jaws" and i == 0:      # hold the bound where the face fills the lens
        t = 15 / FPS + (t - 15 / FPS) * .25
    return hop_run(t, i, fly=fly)
