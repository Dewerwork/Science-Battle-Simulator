"""The Hopper: bound, long leap, idle and the Alpha rearing.

Legs are always solved from foot goals (hop_legs), in the figure's own space.
hop_run works in seconds, so every limb can run a little early or late and
still meet the ground where the body really is on that frame.
"""
import functools
import math
import random

from build_greybox import FPS, RANGES, V_GRUNT
from forge import sk
from hopper3d import ANKLE as H_ANKLE, ELB, HIP as H_HIP, KNEE as H_KNEE, MID, SHO, TAIL, TOE, WRI
from motion_core import *  # noqa: F403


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
CLAW = (.20, -.033)                                 # front toe claw, from the toe joint
STING = (-1.0, -.86)                                # needle tips, from the tail joint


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


def until(ok, v, step):
    """Move v in steps until ok(v), then close in on the edge so it never ticks."""
    if ok(v):
        return v
    for _ in range(60):
        v += step
        if ok(v):
            break
    bad = v - step
    for _ in range(6):
        m = (v + bad) / 2
        v, bad = (m, bad) if ok(m) else (v, m)
    return v


def clear(a, body, lift, sc):
    """Keep blade tips out of the ground by opening the wrist."""
    for s in "LR":
        hip = turn(sub(S0, PIV), body)
        th = body + a["uarm" + s]
        e = turn(sub(E0, S0), th)
        w = turn(sub(W0, E0), th + a["farm" + s])
        z = PIV[1] + hip[1] + e[1] + w[1] + lift / sc
        c = th + a["farm" + s]
        a["claw" + s] = until(lambda k: min(z + turn(b, c + k)[1] for b in BLADE) > .07, a["claw" + s], -.04)


def clear_tail(a, body, lift, sc):
    """Raise the abdomen until its needles are off the ground."""
    z = PIV[1] + turn(sub(flat(sk(TAIL)), PIV), body)[1] + lift / sc
    a["tail"] = until(lambda k: z + turn(STING, body + k)[1] > .08 / sc, a["tail"], .04)


def track(keys, x):
    """Smooth open curve through (time, value ...) keys at uneven times."""
    x = min(max(x, keys[0][0]), keys[-1][0])
    n = next((k for k in range(len(keys) - 2) if x <= keys[k + 1][0]), len(keys) - 2)
    a, b, c, d = keys[max(0, n - 1)], keys[n], keys[n + 1], keys[min(len(keys) - 1, n + 2)]
    w = c[0] - b[0]
    return [hermite(b[j], c[j], (c[j] - a[j]) / (c[0] - a[0]), (d[j] - b[j]) / (d[0] - b[0]), w, (x - b[0]) / w) for j in range(1, len(b))]


def hermite(a, b, va, vb, w, s):
    """From a to b over w seconds, leaving at speed va and arriving at vb."""
    return (2 * s ** 3 - 3 * s * s + 1) * a + (s ** 3 - 2 * s * s + s) * w * va + (3 * s * s - 2 * s ** 3) * b + (s ** 3 - s * s) * w * vb


# ---------------------------------------------------------------- the bound
HOP = 1.6                # bounds per second
PUSH = .34               # part of the cycle with the hind feet down
MIDS = .15               # and with the middle feet down
HIGH, LEAP = .50, 1.7    # height of a bound, and of the leap over the camera (that arc is in stage())
ROLL = .75               # how far the heel has rolled up when the foot leaves


def hop_run(t, i, speed=V_GRUNT, fly=None, spring=1, hold=lambda t: t):
    """One bound per cycle: land, sink, drive off a straightening leg, trail, tuck, reach.
    fly = (seconds since take-off, length) fits in one long leap; spring scales how high
    the body stands at toe-off and how deep the Alpha sinks; hold bends time for the body but not for the legs."""
    sc = scale("gru", i)
    rate = HOP * (1 + .05 * math.sin(i * 5.3))
    stance, air = PUSH / rate, (1 - PUSH) / rate
    x0 = -.30 if i else -.42           # planted behind the hip, so the leg never over-folds
    leap0 = None if fly is None else t - fly[0]      # when the long leap starts; it is bound 0

    def phase(t):
        """Bounds done so far; a whole number is a landing."""
        if fly is None:
            return rate * t + i * .381
        s = t - leap0
        return PUSH + (s * rate if s < 0 else (1 - PUSH) * s / fly[1] if s < fly[1] else 1 - PUSH + (s - fly[1]) * rate)

    def when(p):
        if fly is None:
            return (p - i * .381) / rate
        return leap0 + ((p - PUSH) / rate if p < PUSH else (p - PUSH) / (1 - PUSH) * fly[1] if p < 1 else fly[1] + (p - 1) / rate)

    def cycle(t):
        p = phase(t)
        n = math.floor(p)
        return n, p - n, fly is not None and n == 0

    def trunk(t):
        """Lift, true height and pitch of the body."""
        n, p, big = cycle(t)
        rise = (.45 if big else .18 if i else .25) * spring
        up, high = (fly[1], LEAP) if big else (air, HIGH)
        if p >= PUSH:
            u = (p - PUSH) / (1 - PUSH)
            arc = 4 * high * u * (1 - u)
            z = rise * (1 - u)
            b = track([(0, -.55), (.12, -.38), (.45, -.20), (.7, .10), (.88, .22), (1, .16)], u)[0] if big else at([-.40, -.36, -.16, .06, .20, .16], u)
            return (z, z + arc, b) if big else (z + arc, z + arc, b)
        after = fly is not None and n == 1
        sink, low = (.42, .50) if big or after else (.26 if i else .33 * (.2 + .8 * spring), .42)
        vin = 4 * LEAP / fly[1] if after else (4 * HIGH + (.18 if i else .25) * spring) / air
        u, low = p / PUSH, low * stance
        s = u * stance
        z = hermite(0, -sink, -vin, 0, low, s / low) if s < low else hermite(-sink, rise, 0, (4 * high - rise) / up, stance - low, (s - low) / (stance - low))
        return z, z, at([.16, .16, .04, -.55] if big else [.16, .14, 0, -.40], u)

    vz = lambda t: (trunk(t + .01)[1] - trunk(t - .01)[1]) / .02
    lift, height, body = trunk(hold(t))
    ground = lambda t: -trunk(hold(t))[1] / sc      # the floor, seen from the figure
    here = ground(t)

    def hind(lag):
        """Toe goal, foot pitch and sideways opening of a leg running lag seconds late."""
        n, p, big = cycle(t - lag)
        def planted(s, floor):       # heel peels up round the front claw, which stays put
            w = ROLL * max(0, (s / stance - .55) / .45) ** 1.5
            q = turn(CLAW, w)
            return x0 + CLAW[0] - speed * s / sc - q[0], floor + T0[1] + CLAW[1] - q[1], w
        if p < PUSH:
            return *planted(p / rate, here), 0
        u = (p - PUSH) / (1 - PUSH)
        k = (.085 / fly[1], .42, .62, .82) if big else (.2, .4, .6, .8)
        x, z, w = track([(0, *planted(stance, ground(when(n + PUSH) + lag))), (k[0], -2.45, .10, 1.0), (k[1], -2.30, .30, 1.1),
                         (k[2], -1.25, .42, .55), (k[3], -.45, .25, -.10), (1, *planted(0, ground(when(n + 1) + lag)))], u)
        wide = track([(0, 0), (k[0], -.10), (k[1], -.06), (k[2], .38), (k[3], .30), (1, 0)], u)[0]
        return x, max(z, here + .06 + .20 * math.sin(max(0, w))), w, wide

    def middle(lag, turnabout):
        """Tip goal and opening of a middle leg: one slap at the ground, then scrabbling for a hold."""
        n, p, big = cycle(t - lag)
        x1 = .40
        planted = lambda s, floor: (x1 - speed * s / sc, floor + .015)
        if p < MIDS:
            return *planted(p / rate, here), 0
        u = (p - MIDS) / (1 - MIDS)
        x, z = track([(0, *planted(MIDS / rate, here)), (.2, -.12, .16), (.45, .20, .30), (.75, .50, .36), (.9, .56, .20), (1, *planted(0, ground(when(n + 1) + lag)))], u)
        w = math.sin(math.pi * u) * (1.3 * (1 - smooth(.6, .88, u)) if big else 1)
        ph = math.tau * 4.8 * t + i * 1.9 + turnabout
        return x + .17 * w * math.sin(ph), max(z + .12 * w * math.cos(ph), here + .05), .40 * w

    first, late = i % 2, (.02 + .05 * ((i * .618 + .5) % 1)) / rate
    legs = [hind(late * (k != first)) for k in (0, 1)]
    arms = [middle(.09 / rate * (k == first), math.pi * k) for k in (0, 1)]
    a = {}
    hop_legs(a, body, [g[:2] for g in legs], [g[2] for g in legs], [g[:2] for g in arms])
    uneven = 1 + .25 * math.sin(i * 2.7)
    for s, y, g, m in zip("LR", (1, -1), legs, arms):
        a["thigh" + s] = (0, a["thigh" + s], -y * g[3] * uneven)
        a["fleg" + s] = (0, a["fleg" + s], y * m[2] * uneven)

    t1 = hold(t)
    n, p, big = cycle(t1)
    hang = max(0, (p - PUSH) / (1 - PUSH)) * (1 - max(0, (p - PUSH) / (1 - PUSH))) * 4
    since = t1 - when(n)                    # since the feet hit
    slap = math.exp(-9 * since) * math.sin(22 * since)
    a["body"] = (.08 * hang * math.sin(i * 1.7 + n * 2.4), body, .06 * hang * math.sin(i + n * 1.9))
    a["head"] = -.75 * body + .10 * slap + .04 * math.sin(t1 * 9 + i)
    j = .16 + .10 * math.sin(t1 * 11 + i * 2) + .12 * slap
    a["jawL"], a["jawR"] = (0, 0, j), (0, 0, -j)
    for k, s in enumerate("LR"):            # blades dragged down by the landing, thrown up by the push
        n, p, big = cycle(t1 - .06 / rate * k)
        q = PUSH + .1 * (1 - PUSH) if big else .50
        a["uarm" + s], a["farm" + s], a["claw" + s] = track(
            [(0, -.38, -.05, -.05), (.10, -.10, .05, -.05), (.20, -.08, .0, -.15), (PUSH, -.40, -.30, .10), (q, -1.10, -.50, .32),
             (.72, -.95, -.35, .20), (.88, -.70, -.10, -.02), (1, -.38, -.05, -.05)], p)
    v = vz(t - 1.5 / FPS)                   # the abdomen drags behind the body, then slaps down
    a["tail"] = min(.42, max(-.40, .05 - .07 * v)) + .12 * slap
    clear_tail(a, body, height, sc)
    a["tail"] = (0, a["tail"], .16 * math.sin(math.tau * (phase(t) - .15) + i * 2.1))
    for k, (s, y) in enumerate((("L", 1), ("R", -1))):
        v = vz(t - (2.5 + k) / FPS)
        a["feeler" + s] = (y * (.10 + .01 * abs(v)) + .06 * math.sin(t * 8 + i), min(.12, max(-.60, -.22 - .06 * v)), 0)
    clear(a, body, height, sc)
    return lift, a


# ---------------------------------------------------------------- waiting
def pulse(k, up, down, stay=0):
    """0 to 1 and back: k frames in, over up, stay and down frames."""
    return smooth(0, up, k) * (1 - smooth(up + stay, up + stay + down, k))


@functools.lru_cache(None)
def flicks(i):
    """Frames on which this insect snaps its head round, and to where: (frame, yaw, pitch)."""
    r, slow, size = random.Random(i * 37 + 5), 1 if i else 1.6, 1 if i else 1.3
    out, f = [(-99, 0, 0)], r.uniform(-20, 0)
    while f < RANGES["04_sword"][1]:
        out.append((f, size * r.uniform(-.12, .12), size * r.uniform(-.08, .08)))
        f += slow * r.uniform(10, 22)
    return out


def flick(i, f, over=0):
    """Head yaw and pitch: two frames to snap round, then dead still. over adds a whip past it."""
    seq = flicks(i)
    n = max(k for k, q in enumerate(seq) if q[0] <= f) or 1
    k = f - seq[n][0]
    e = smooth(0, 2, k) * (1 + over * math.exp(-k / 3) * math.cos(k * .9))
    return [a + (b - a) * e for a, b in zip(seq[n - 1][1:], seq[n][1:])]


def rearing(f):
    """The Alpha's heave in shot 03: a burst from f139, past the top, and settling."""
    if f < 149:
        return 1.10 * (1 - (1 - max(0, f - 139) / 10) ** 2.4)
    return 1 + .10 * math.exp(-(f - 149) / 5) * math.cos((f - 149) * .55)


STEPS = (("hind", 0), ("mid", 1), ("hind", 1), ("mid", 0))      # which foot moves, in order


def stepping(t, i, sc):
    """Shuffling on the spot: foot shifts (dx, dz) for hind and middle pairs, and how unsettled the body is."""
    every = 1.3 + 1.1 * (i * .618 % 1)
    n, s = divmod(t + (i * .37 + .35) * every, every)
    out, busy = {"hind": [None, None], "mid": [None, None]}, 0
    for k, (kind, side) in enumerate(STEPS):
        q = s * FPS - k * .16 * FPS                      # frames into this foot's move
        size, high = (.065, .19) if kind == "hind" else (.07, .13)
        dx = size * (1 if n % 2 else -1) * (2 * smooth(1, 4.2, q) - 1)
        dz = high * math.sin(math.pi * min(1, max(0, q - 1) / 3.2))
        if kind == "mid" and (n + i + side) % 3 == 0:    # drums the ground twice while it waits
            r = s * FPS - .85 * every * FPS
            dz += .05 * abs(math.sin(math.pi * r / 3)) * (0 < r < 6)
        out[kind][side] = dx / sc, dz / sc
        busy += (1 if side else -1) * pulse(q, 2, 4)
    return out, busy


def hop_idle(f, i, rears=False):
    """Crouched, twitching and shuffling through shots 01 to 04; the Alpha rears in 03."""
    sc, t = scale("gru", i), f / FPS
    rise = lambda lag=0: rearing(f - lag) if rears else 0
    alive = .25 + .75 * smooth(.1, .6, math.sin(t * 1.3 + i * 2.4))
    steps, busy = stepping(min(f, 132) / FPS if rears else t, i, sc)      # it stands still to rear
    back, y = GRUNT_FORM[i]

    crouch, blades, ears, open_, nod, shake, hop, toes_up = 0, 0, 0, 0, 0, 0, 0, 0
    # 01: from this far only big moves show. A wave of raised blades, back to front;
    # two of them spring on the spot; the Alpha snaps its blades open and the front three shrink.
    rank = sorted(range(10), key=lambda k: -GRUNT_FORM[k][0]).index(i)
    wave = pulse(f - 24 - 1.5 * rank, 3, 7, 2)
    blades -= .80 * wave
    crouch += .05 * pulse(f - 22 - 1.5 * rank, 3, 5)
    if i in (4, 7):
        k = f - (34 if i == 4 else 39)
        u = (k - 5) / 10
        crouch += .20 * pulse(k, 4, 2) + .15 * pulse(k - 14, 2, 6)
        if 0 < u < 1:
            hop = .60 * 4 * u * (1 - u)
            toes_up = math.sin(math.pi * u)
        blades -= .75 * pulse(k - 4, 3, 5, 3)
    if i == 0:
        k = f - 56
        blades -= .85 * pulse(k, 2, 5, 7)
        shake = .13 * math.sin(math.tau * 3 * k / FPS) * pulse(k, 2, 4, 8)
    elif i < 4:
        crouch += .10 * pulse(f - 58 - i, 2, 7, 3)
        ears -= .30 * pulse(f - 59 - i, 2, 7, 3)
    # 03: a start as its own embers light, then the ripple out from the Alpha's burst
    if i:
        k = f - RANGES["03_grunts"][0] - 1 - i
        crouch += .05 * pulse(k, 2, 10)
        ears -= .35 * pulse(k - 1, 2, 10)
        open_ += .15 * pulse(k, 2, 10)
        k = f - 139 - math.hypot(back, y) / .8
        crouch += .12 * pulse(k, 3, 14, 6)
        ears -= .30 * pulse(k - 1, 3, 12, 6)
        nod += .10 * pulse(k, 3, 14, 6)
        if i in (1, 2, 5):
            k = pulse(f - 151 - i, 3, 8, 4)
            blades -= .75 * k
            crouch -= .08 * k
    # the Alpha: coil, burst, take the weight, then hold it alive
    coil = smooth(132, 137.5, f) * (1 - smooth(139, 142, f)) if rears else 0
    load = pulse(f - 149, 2, 6) if rears else 0
    live = smooth(154, 158, f) if rears else 0
    sway = .035 * math.sin(math.tau * 1.1 * t) * live
    yaw_h, nod_h = flick(i, f)

    lift = -.17 + .012 * math.sin(t * 2.1 + i) - .035 * abs(busy) - crouch - .16 * coil + .17 * rise() - .03 * load + hop / sc
    body = .05 - .54 * rise() + .15 * coil + .03 * abs(busy) + .35 * crouch + .012 * alive * math.sin(t * 3.1 + i) + sway - .20 * toes_up
    surge = .06 * coil - .20 * rise()          # throws its weight back over the hind feet
    roll, yaw = .02 * busy, .04 * busy + .06 * math.sin(i * 1.9 + t * .5)
    a = {"body": (roll, body, yaw), "root@loc": (-surge * sc, 0, 0)}
    a["head"] = (0, .10 + .38 * rise(2) + nod_h - .8 * (body - .05 + .54 * rise()) * (1 - .5 * coil) + nod, yaw_h + shake)
    floor = [-lift - y * .54 * roll for y in (1, -1)]          # each foot on its own side of the roll
    up = .55 * toes_up * hop / sc
    toes = [(T0[0] + x + dx - surge, T0[1] + z + dz + up) for x, z, (dx, dz) in zip((.05, -.10), floor, steps["hind"])]
    mids = []
    for k, (x, z, (dx, dz)) in enumerate(zip((.06, -.10), floor, steps["mid"])):
        r, ph = rise(2 + k), math.tau * 2.2 * t + math.pi * k   # held up, they paw the air by turns
        mids.append((M4[0] + x + dx - surge + .30 * r + live * .08 * math.cos(ph),
                     z + dz + up + (.62 - .18 * k) * r + live * .12 * math.sin(ph)))
    hop_legs(a, body, toes, (.5 * toes_up,) * 2, mids)
    for k, (s, y) in enumerate((("L", 1), ("R", -1))):
        a["thigh" + s], a["fleg" + s] = (0, a["thigh" + s], -yaw), (0, a["fleg" + s], -yaw)     # feet stay put as it turns
        g = .04 * alive * math.sin(t * 5 + i * 3 + y)
        late = 3 * k
        a["uarm" + s] = .10 - .68 * rise(4 + late) + g + blades - .10 * coil + .03 * live * math.sin(math.tau * 5 * t + k)
        a["farm" + s] = .10 - .25 * rise(6 + late) + .35 * blades - .30 * coil
        a["claw" + s] = .02 + .30 * rise(8 + late) + g - .10 * coil - open_ - .3 * blades
        j = .06 + .05 * alive * math.sin(t * 6 + i) + .15 * wave
        if rears:           # gapes at the top, snaps, gapes again
            j += .50 * (smooth(147, 150, f) - .7 * pulse(f - 153, 3, 3))
        a["jaw" + s] = (0, 0, y * j)
        fy, fp = flick(i, f - 2 - k, .3)
        a["feeler" + s] = (.10 * math.sin(t * 2.3 + i + y) + .8 * fy, .10 * math.sin(t * 1.7 + i * 2 + y) + 1.6 * fp + ears - .15 * rise(4) - .5 * (rise(1) - rise(5)), 0)
    a["tail"] = -.18 + .35 * rise(5) + 1.0 * (rise(5) - rise(9)) - .12 * coil + .04 * busy + .5 * crouch + .03 * alive * math.sin(t * 2.7 + i)
    clear_tail(a, body, lift * sc, sc)
    clear(a, body, lift * sc, sc)
    return lift * sc, a


def hop_shot(i, f, shot):
    """Any Hopper on frame f, except the Alpha in shot 09."""
    if shot in ("01_wide", "02_brothers", "03_grunts", "04_sword"):
        return hop_idle(f, i, i == 0 and f >= RANGES["03_grunts"][0])
    t = (f - RANGES[shot][0]) / FPS
    if shot.startswith("08"):
        t = (f - RANGES["08a_visor"][0]) / FPS
        if i == 0:
            if shot == "08b_jaws":     # the body holds where the face fills the lens; the legs run on
                return hop_run(t, i, spring=.5, hold=lambda t: 15 / FPS + (t - 15 / FPS) * .25)
            return hop_run(t, i, spring=.5)
    if shot in ("09_leap", "10_title"):      # slow motion behind the leaders
        t = min(f, RANGES["09_leap"][1]) - RANGES["09_leap"][0]
        t = t / FPS * .3 + i * .1
    fly = None
    if shot == "06_swarm":
        back, y = GRUNT_FORM[i]
        if abs(y) < .5:
            fly = t - (5.3 + back) / V_GRUNT, 8 / V_GRUNT
    return hop_run(t, i, fly=fly)
