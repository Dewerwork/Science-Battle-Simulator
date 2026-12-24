"""Moving details on top of motion.py: saw chains, flag, antennas, and the loose
ends of the Hoppers (abdomen, feelers, the Alpha's quills).

Nothing here is posed by hand. Every loose section hangs on its parent by a damped
spring, so it drags, whips and settles from whatever motion the figure has.
"""
import math

import numpy as np

import motion
from build_greybox import FPS, RANGES, bake, smooth, stage
from forge import at
from hopper3d import ABDOMEN, CUTS, TAIL
from ram3d import LINKS, chain_path, on_chain, saw

SHOTS = [r for s, r in RANGES.items() if s != "10_title"]       # the figures are out of sight in 10
END = SHOTS[-1][1]
KEYS = list(range(1, END + 1))
F = np.array(KEYS)
CHARGE, RUN, LEAP = (RANGES[s][0] for s in ("04_sword", "05_track", "09_leap"))
SLOW = .35                          # how fast time runs in the leap
T = np.cumsum(np.where(F >= LEAP, SLOW, 1)) / FPS      # seconds as the figures live them
ease = np.vectorize(smooth, otypes=[float])
VISOR = [35, 9, 15, 21, 27]         # frames into shot 02, as in build_greybox.act()


class Moves:
    """One figure's channels as arrays over all frames, read once."""

    def __init__(self, side, i):
        self.pose = [motion.pose(side, i, f) for f in KEYS]
        k = motion.scale(side, i)
        at = np.array([stage(side, i, f)[:3] for f in KEYS]) + [a.get("root@loc", (0, 0, 0)) for _, a in self.pose]
        self.size = k
        self.x = at[:, 0] * (1 if side == "bro" else -1) / k        # metres run, in the figure's own size
        self.z = (at[:, 2] + [z for z, _ in self.pose]) / k

    def turn(self, axis, *keys):
        """Summed angle of a chain of joints: how its end is turned in the world."""
        v = lambda q: q[axis] if isinstance(q, tuple) else q if axis == 1 else 0
        return np.array([sum(v(a.get(k, 0)) for k in keys) for _, a in self.pose], float)

    def lifted(self, key):
        return np.array([a.get(key + "@loc", (0, 0, 0))[2] for _, a in self.pose])


def lag(drive, hz, damp):
    """How far a sprung end trails behind drive. It starts afresh at every cut, after a run-up that
    mirrors the first frames, so it is already moving when the shot opens."""
    out = np.zeros(len(drive))
    w = math.tau * hz
    for a, b in SHOTS:
        d = drive[a - 1:b]
        n = min(len(d) - 1, 16)
        d = np.r_[2 * d[0] - d[n:0:-1], d]
        dt = (SLOW if a == LEAP else 1) / FPS / 8
        v = (d[n] - d[0]) / n / dt / 8
        x = d[0] - 2 * damp / w * v         # steady drag at the mean speed
        for j in range(1, len(d)):
            for s in range(1, 9):
                g = d[j - 1] + (d[j] - d[j - 1]) * s / 8
                v += (w * w * (g - x) - 2 * damp * w * v) * dt
                x += v * dt
            if j >= n:
                out[a - 1 + j - n] = x - d[j]
    return out


def soft(a, most):
    """Bend no further than most, without a corner."""
    return most * np.tanh(a / most)


def idle(run_from=CHARGE + 17, over=14):
    """1 while a squad waits, fading as the charge starts."""
    return 1 - ease(run_from, run_from + over, F)


def key(ob, path, rows):
    """Replace whatever act() wrote on this channel."""
    ad = ob.animation_data
    if ad and ad.action:
        for layer in ad.action.layers:
            for bag in layer.strips[0].channelbags:
                for fc in [c for c in bag.fcurves if c.data_path == path]:
                    bag.fcurves.remove(fc)
    bake(ob, path, KEYS[-len(rows):], rows)


def swing(ob, y, x=0.0, z=0.0):
    key(ob, "rotation_euler", np.stack(np.broadcast_arrays(x, y, z), 1).astype(float).tolist())


# ---------------------------------------------------------------- the Ram
def chain_speed(i, f):
    """Links per frame. Near .5 a row of equal teeth flickers, above it they seem to run backwards."""
    full = (.36, .33, .35, .31, .34)[i]
    if f >= LEAP:           # slow motion, then the edge bites
        return {404: .17, 405: .10, 406: .03, 407: .09, 408: .03}.get(f, .20)
    if i:                   # the brothers start theirs as they set off
        return full * smooth(CHARGE + 17 + 2 * i, CHARGE + 27 + 2 * i, f)
    pulls = {176: .16, 177: .24, 178: .08, 179: .02, 180: .20, 181: .30, 182: .16}
    return pulls.get(f, full * smooth(181, 185, f))


def chain(i, weapon):
    L, w = saw(i == 0)
    path, step = chain_path(L, w), 1 / LINKS[i == 0]
    first = CHARGE + 5
    run = np.cumsum([chain_speed(i, f) for f in range(first, END + 1)]) * step
    for ob in weapon.children:
        at = [on_chain(path, (ob["at"] + r) * path[1][-1]) for r in run]
        key(ob, "location", [(x, 0, z) for x, z, _ in at])
        key(ob, "rotation_euler", [(0, a, 0) for *_, a in at])


def antenna(i, m, parts):
    pitch = m.turn(1, "root", "hip", "torso", "pack") + 1.2 * m.x + 1.1 * m.z
    roll = m.turn(0, "root", "hip", "torso", "pack")
    lit = np.maximum(0, F - RANGES["02_brothers"][0] - VISOR[i]) / FPS     # twang as the power comes on
    twang = .07 * np.exp(-4 * lit) * np.sin(22 * lit)
    a, b = soft(1.2 * lag(pitch, 3.4, .16), .22), soft(lag(roll, 3.0, .25), .10)
    a2 = soft(1.4 * lag(pitch + a, 3.0, .20) + twang + .012 * np.sin(5 * T + 2 * i), .32)
    swing(parts["whip"], a, b)
    swing(parts["whip2"], a2, soft(lag(roll + b, 2.6, .25), .16))


def banner(m, ob):
    """A wave that runs from the pole to the torn edge, faster in the charge."""
    go = 1 - idle(CHARGE + 18, 17)
    leap = F >= LEAP
    turns = np.where(leap, .8, .8 + 1.2 * go)                  # waves a second
    swell = np.where(leap, 1.0, .9 + .3 * go)
    yaw = lag(m.turn(2, "root", "hip", "torso", "pack"), 1.5, .45)
    swell = swell + np.minimum(.5, 2 * np.abs(yaw)) * leap      # the swing cracks it
    phase = np.cumsum(turns) / FPS * math.tau
    drop = np.clip(-3.5 * lag(m.z, 3.0, .3), 0, .5)             # and each footfall snaps it
    sag = np.where(leap, 0, (1 - go) * (.35 + .25 * np.sin(2.1 * T))) + drop * go
    keys = ob.data.shape_keys
    for k, v in (("S", swell * np.cos(phase)), ("C", -swell * np.sin(phase)), ("sag", sag)):
        key(keys, f'key_blocks["{k}"].value', [(float(q),) for q in v])
    swing(ob, 0, 0, soft(yaw, .22))


# ---------------------------------------------------------------- the Hopper
def low_tail(m, bends):
    """Height of the lowest point of the abdomen above the sand, for the angles of its three joints."""
    joints = [(0, 1.0), (-TAIL[0], TAIL[1])] + [(p.x, p.z) for p in (at(ABDOMEN, CUTS[1]), at(ABDOMEN, CUTS[2]))]
    end = at(ABDOMEN, .93)
    tips = [(end.x - .16, end.z - .15), (end.x - .13, end.z - .21), (end.x, end.z - .06), (joints[3][0], joints[3][1] - .10)]

    def spin(x, z, a):
        c, s = np.cos(a), np.sin(a)
        return x * c + z * s, z * c - x * s
    low = []
    for p in tips:
        x, z = p
        for (jx, jz), a in list(zip(joints, bends))[::-1]:
            x, z = spin(x - jx, z - jz, a)
            x, z = x + jx, z + jz
            if (jx, jz) == joints[0]:
                z = z + m.lifted("body")[:, None]
        x, z = spin(x, z, m.turn(1, "root")[:, None])
        low.append((z + m.z[:, None]) * m.size)
    return np.min(low, 0)


def abdomen(i, m, parts):
    """Two sections dragging behind the first, then curled up as far as the ground asks."""
    base = m.turn(1, "root", "body", "tail") + .5 * m.z
    calm = idle()
    a = soft(lag(base, 3.4, .45) + .035 * calm * np.sin(6.9 * T + i), .26)
    b = soft(1.2 * lag(base + a, 2.8, .40) + .05 * calm * np.sin(6.9 * T + i - .9), .30)
    fall = (F >= LEAP) * (i == 0)       # the Alpha: stretched out in the leap, sweeping under as the body turns
    a = a + fall * (.20 - .32 * ease(LEAP + 3, LEAP + 21, F))
    b = b + fall * (.32 - .54 * ease(LEAP + 6, LEAP + 24, F))
    curl = np.linspace(0, 1.2, 49)
    bends = [m.turn(1, "body")[:, None], m.turn(1, "tail")[:, None], a[:, None] + .5 * curl, b[:, None] + .5 * curl]
    clear = low_tail(m, bends) > .05
    need = np.where(clear.any(1), curl[clear.argmax(1)], curl[-1])
    lift = np.zeros(END)
    for p, q in SHOTS:          # widen each peak, then blur it, so the curl never jumps
        n = np.pad(need[p - 1:q], 6, mode="edge")
        n = np.array([n[j - 3:j + 4].max() for j in range(3, len(n) - 3)])
        lift[p - 1:q] = np.convolve(n, np.array([1, 3, 5, 6, 5, 3, 1]) / 24, "valid")
    swing(parts["tail2"], a + .5 * lift)
    swing(parts["tail3"], b + .5 * lift)


def flick(i, s, late):
    """A quick twitch about every two seconds, passed along the feeler."""
    t = (F + 17 * i + 29 * (s > 0) - late) % (50 + 3 * i)
    return np.where(t < 2, t / 2, np.maximum(0, 1 - (t - 2) / 8) ** 2)


def feelers(i, m, parts):
    calm = idle()
    for k, s in (("L", 1), ("R", -1)):
        base = m.turn(1, "root", "body", "head", "feeler" + k) + .25 * m.z
        roll = m.turn(0, "root", "body", "head", "feeler" + k)
        a = lag(base, 3.2, .30) + calm * (.08 * np.sin(1.7 * (T - .2) + 2 * i + s) - .20 * flick(i, s, 2))
        a = soft(a, .30)
        b = soft(lag(roll, 2.6, .3) + .05 * np.sin(8 * (T - .10) + i) * s, .16)
        swing(parts["feeler2" + k], a, b)
        if "feeler3" + k in parts:
            a = 1.2 * lag(base + a + .20 * m.z, 2.4, .28) + calm * (.13 * np.sin(1.7 * (T - .45) + 2 * i + s) - .28 * flick(i, s, 4))
            swing(parts["feeler3" + k], soft(a, .36), soft(lag(roll + b, 2.2, .3) + .07 * np.sin(8 * (T - .2) + i) * s, .20))


def quills(m, parts):
    """They bristle when the Alpha rears, lie back in the run and flop with every bound."""
    pitch = m.turn(1, "root", "body")
    calm = idle()
    rear = np.clip((-pitch - .10) / .34, 0, 1)
    want = np.where(F >= LEAP, .25, calm * .28 * rear * rear * (3 - 2 * rear) + (1 - calm) * .10)
    for k in range(5):
        w = want.copy()
        for a, b in SHOTS:              # one after the other, front to back
            w[a - 1:b] = np.interp(np.arange(a, b + 1) - 2 * k, np.arange(a, b + 1), want[a - 1:b])
        rattle = .07 * w * np.sin(60 * T + 1.9 * k)
        swing(parts[f"quill{k}"], soft(w + lag(w, 2.4 - .15 * k, .35) + .7 * lag(pitch, 4.2 - .3 * k, .28) + rattle, .5))


def animate(cast, frames):
    """cast: [(side, i, parts)]. Runs after every figure has its poses."""
    for side, i, parts in cast:
        m = Moves(side, i)
        if side == "bro":
            chain(i, parts["weapon"])
            banner(m, parts["flag"]) if i == 0 else antenna(i, m, parts)
        else:
            abdomen(i, m, parts)
            feelers(i, m, parts)
            if i == 0:
                quills(m, parts)
