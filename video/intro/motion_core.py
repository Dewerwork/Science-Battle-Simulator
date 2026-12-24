"""Sizes, formation and limb solving shared by motion_ram, motion_hopper and motion_clash."""
import math

from build_greybox import smooth  # noqa: F401  (used by the motion files)
from forge import at, linear  # noqa: F401

BRO_SCALE, SGT_SCALE = 1.15, 1.24
GRUNT_SCALE, ALPHA_SCALE = 1.05, 1.47
# wider than the grey-box: a Ram is two metres across the shoulders
BRO_FORM = [(0, 0), (1.9, 1.75), (2.4, -1.65), (4.2, .25), (4.6, 2.9)]
GRUNT_FORM = [(0, 0), (1.7, -1.75), (2.1, 1.65), (3.4, -3.3), (3.3, -.1), (3.8, 3.2), (4.8, -1.8), (5.2, 1.6), (6.5, -3.2), (6.4, 0)]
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


def mix(a, b, k):
    v = lambda q: q if isinstance(q, tuple) else (0, q, 0)
    keys = {*a[1], *b[1]}
    return a[0] * (1 - k) + b[0] * k, {n: tuple(x * (1 - k) + y * k for x, y in zip(v(a[1].get(n, 0)), v(b[1].get(n, 0)))) for n in keys}
