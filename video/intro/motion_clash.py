"""The leaders in the quick cuts of shot 08, and meeting in the air in shot 09."""
import math

from build_greybox import RANGES
from motion_core import *  # noqa: F403
from motion_hopper import hop_legs
from motion_ram import ram_leg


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


def closeup(side, i, f, shot, z, a):
    """Acting laid over the run cycle for the leaders' close-ups."""
    if i or side == "bro":
        return z, a
    if shot == "08b_jaws":
        j = .10 + .75 * smooth(0, 6, f - RANGES[shot][0])
        a["jawL"], a["jawR"] = (0, 0, j), (0, 0, -j)
        a["head"] -= .22
        for s in "LR":
            a["uarm" + s], a["farm" + s] = -1.25, -.75
    if shot == "08d_claw":      # one clean slash across the lens
        k = smooth(0, 1, (f - RANGES[shot][0]) / 8)
        for s, lag in (("R", 0), ("L", .25)):
            q = max(0, k - lag)
            a["uarm" + s], a["farm" + s], a["claw" + s] = -1.25 + 1.20 * q, -.50 + .35 * q, .05 + .20 * q
    return z, a
