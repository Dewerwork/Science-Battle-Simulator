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
from build_greybox import RANGES
from motion_clash import closeup, hop_leap, ram_leap
from motion_core import BRO_FORM, GRUNT_FORM, scale, wrap  # noqa: F401
from motion_hopper import hop_shot
from motion_ram import ram_shot


def cheat(side, i, f):
    """Nudge a leader (x, z) in a close-up whose feet are out of frame, so the
    locked camera finds the part it was aimed at."""
    if i == 0 and side == "bro" and RANGES["08a_visor"][0] <= f <= RANGES["08a_visor"][1]:
        return -.42, .38
    return 0, 0


def pose(side, i, f):
    shot = next(s for s, (a, b) in RANGES.items() if a <= f <= b)
    if shot in ("09_leap", "10_title") and i == 0:
        a, b = RANGES["09_leap"]
        return (ram_leap if side == "bro" else hop_leap)(min(1, (f - a) / (b - a)))
    z, a = (ram_shot if side == "bro" else hop_shot)(i, f, shot)
    return closeup(side, i, f, shot, z, a)
