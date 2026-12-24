"""Six directions for the Grunts, as concept sketches.

    python grunts.py outdir brother_side.png      (needs numpy, scipy, pillow)

The second file is any transparent side view of a Brother, for scale.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from paint import H, PPM, Sketch, curve

HERE = os.path.dirname(os.path.abspath(__file__))

SKIN, DARK, BONE, GLOW = (.30, .15, .11), (.095, .062, .066), (.66, .54, .39), (1, .5, .1)
PALE, ASH = (.46, .33, .27), (.20, .17, .165)


def blade(s, pts, w, base, far=0, col=BONE, teeth=0):
    """Curved cutting limb: broad at the root third, needle at the tip."""
    s.stroke(pts, [w * .55, w, w * .85, w * .5, .002], base, col, far, tex="fib", k=3, amt=.05, gloss=.7)


def leg(s, pts, w, base, far=0, col=SKIN, toes=3, L=.15, d=-1):
    s.stroke(pts, w, base, col, far, tex="fib", k=7, amt=.13, gloss=.2)
    x, y = pts[-1]
    for k in range(toes):
        s.stroke([(x, y + .02), (x + d * L * (.55 - .12 * k), y + .035), (x + d * L * (1 - .25 * k), .004 if y < .12 else y - .05 - .02 * k)], [.018, .015, .002], base + .02 + .01 * k, BONE, far, gloss=.6)


def stalker(s):
    """Tall, starved sprinter. Blank blade of a face. Hands are the weapon."""
    f = .38
    # far side
    s.stroke([(-.28, 1.50), (-.60, 1.22), (-.80, 1.10)], [.075, .055, .035], -.3, SKIN, f, tex="fib", k=7)
    s.stroke([(-.80, 1.10), (-1.05, 1.28), (-1.28, 1.42)], [.036, .045, .026], -.28, SKIN, f, tex="fib", k=7)
    for a, b in (((-1.55, 1.60), (-1.88, 1.52)), ((-1.60, 1.48), (-1.92, 1.33)), ((-1.55, 1.38), (-1.80, 1.18)), ((-1.40, 1.32), (-1.52, 1.12))):
        s.stroke([(-1.27, 1.42), a, b], [.020, .024, .002], -.25, BONE, f, gloss=.6)
    s.stroke([(.38, 1.05), (.72, .86), (.98, .72)], [.10, .085, .045], -.3, SKIN, f, tex="fib", k=7)
    leg(s, [(.98, .72), (1.28, .74), (1.58, .60), (1.72, .40)], [.045, .042, .022, .020], -.28, f, d=.6)
    # quills streaming off the shoulders
    for k in range(9):
        x, y = -.22 + k * .062, 1.60 - k * .035
        L = (.55, .85, .62, 1.0, .7, .9, .55, .6, .4)[k]
        s.stroke([(x, y), (x + L * .45, y + .17 - k * .012), (x + L, y + .15 - k * .03)], [.016, .012, .001], -.06 + .004 * k, ASH, .08, gloss=.5)
    # trunk: ribcage hung from a whip of a spine
    s.stroke([(.46, 1.02), (.28, 1.14), (.08, 1.30), (-.14, 1.45), (-.34, 1.52)], [.075, .062, .105, .165, .10], 0, SKIN, tex="fib", k=6, amt=.10)
    for k in range(6):
        x, y = -.20 + k * .062, 1.56 - k * .052
        s.stroke([(x, y), (x - .055, y - .13), (x - .035, y - .25 + k * .016)], [.013, .016, .004], .10, PALE, gloss=.35)
    for k in range(5):
        x, y = -.172 + k * .062, 1.47 - k * .052
        s.stroke([(x, y), (x - .035, y - .07), (x - .028, y - .13)], [.002, .010, .002], .165, GLOW, glow=1)
    for k in range(11):
        t = k / 10
        s.stroke([(-.32 + .74 * t, 1.61 - .50 * t ** 1.15), (-.28 + .74 * t, 1.655 - .52 * t ** 1.15)], [.024, .006], .06, DARK, gloss=.6)
    s.stroke([(.40, 1.04), (.50, 1.06), (.60, .98), (.66, .86)], [.07, .05, .02, .003], -.02, DARK, tex="seg", k=5)
    # neck and the face: one long unbroken plate, no eyes, no mouth, a split
    s.stroke([(-.30, 1.52), (-.45, 1.60), (-.58, 1.56)], [.085, .055, .05], .03, SKIN, tex="fib", k=8)
    s.shape([(-.50, 1.70), (-.62, 1.70), (-.80, 1.56), (-.95, 1.34), (-1.05, 1.08), (-.93, 1.20), (-.80, 1.34), (-.66, 1.44), (-.52, 1.50), (-.44, 1.60)],
            .10, DARK, .07, tex="rays", k=60, amt=.05, soft=.07, gloss=.9)
    s.shape([(-.52, 1.69), (-.44, 1.60), (-.30, 1.70), (-.10, 1.84), (-.30, 1.80)], .09, DARK, .04, soft=.05, gloss=.8)
    s.stroke([(-.62, 1.60), (-.80, 1.45), (-.96, 1.21)], [.002, .013, .001], .20, GLOW, glow=1)
    # near leg, driving
    s.stroke([(.42, 1.04), (.18, .92), (-.04, .74)], [.115, .095, .045], .10, SKIN, tex="fib", k=7, amt=.14)
    leg(s, [(-.04, .74), (.12, .58), (.30, .40), (.24, .20), (.12, .055)], [.046, .056, .026, .020, .022], .13, L=.22)
    s.stroke([(.02, .72), (-.09, .78), (-.16, .90)], [.03, .02, .002], .2, BONE)
    # near arm, cocked back to swing
    s.stroke([(-.20, 1.50), (-.10, 1.28), (.12, 1.10), (.22, 1.02)], [.095, .066, .042, .034], .20, SKIN, tex="fib", k=7, amt=.14)
    s.stroke([(.22, 1.02), (.08, .90), (-.14, .84), (-.28, .82)], [.038, .052, .034, .028], .23, SKIN, tex="fib", k=7, amt=.14)
    s.stroke([(.20, 1.0), (.32, 1.02), (.46, 1.12)], [.032, .02, .002], .25, BONE)
    for a, b in (((-.60, .92), (-.98, .74)), ((-.64, .81), (-1.02, .56)), ((-.58, .72), (-.86, .42)), ((-.44, .70), (-.56, .48))):
        s.stroke([(-.26, .82), a, b], [.022, .027, .0015], .27, BONE, tex="fib", k=2, amt=.05, gloss=.7)


def shieldback(s):
    """A knife-edged shell on stilts. You never see a face, only light under the rim."""
    f = .42
    for a, k, t in ((-.42, (-.92, 1.02), (-1.22, .02)), (-.02, (-.22, 1.10), (-.40, .02)), (.36, (.72, 1.12), (.62, .02)), (.66, (1.22, .98), (1.62, .02))):
        s.stroke([(a, .72), k, ((k[0] + t[0]) / 2 + .02 * np.sign(t[0] - k[0]), .52), t], [.030, .030, .020, .002], -.35, DARK, f, tex="seg", k=5, amt=.10)
    blade(s, [(-1.14, .98), (-1.42, 1.02), (-1.72, .86), (-1.93, .52), (-1.98, .28)], .055, -.3, f)
    s.stroke([(-.62, .70), (-.88, .78), (-1.14, .98)], [.05, .05, .035], -.32, DARK, f)
    # soft underside, lit from within
    s.stroke([(-.70, .66), (-.30, .60), (.20, .60), (.72, .70)], [.05, .10, .10, .04], -.1, SKIN, tex="seg", k=12, amt=.15)
    for k in range(9):
        x = -.62 + k * .125
        s.stroke([(x, .645 - .03 * np.sin(k / 8 * 3.1)), (x + .03, .60 - .035 * np.sin(k / 8 * 3.1)), (x + .035, .545)], [.003, .013, .002], .02, GLOW, glow=1)
    # shell: three overlapping plates, edges like axe heads
    s.shape([(1.18, .66), (1.02, .90), (.70, 1.08), (.36, 1.15), (.30, .90), (.42, .70), (.80, .70)], .00, DARK, .12, tex="rings", k=16, amt=.18, soft=.16)
    s.shape([(.62, .72), (.58, 1.02), (.30, 1.22), (-.10, 1.27), (-.24, .98), (-.10, .70), (.24, .66)], .05, DARK, .13, tex="rings", k=15, amt=.18, soft=.17)
    s.shape([(.12, .68), (.12, 1.00), (-.08, 1.24), (-.44, 1.19), (-.78, 1.00), (-1.06, .74), (-1.24, .56), (-.98, .62), (-.60, .62), (-.22, .62)],
            .10, DARK, .14, tex="rings", k=14, amt=.18, soft=.18)
    for x, y, L in ((-.40, 1.18, .20), (-.08, 1.24, .30), (.22, 1.22, .24), (.52, 1.10, .26), (.84, .97, .2)):
        s.stroke([(x, y), (x + L * .6, y + L * .42), (x + L * 1.3, y + L * .40)], [.032, .018, .001], .12, ASH, tex="rib", k=6, amt=.12, gloss=.6)
    s.stroke([(-1.16, .585), (-.80, .625), (-.40, .625)], [.002, .008, .002], .27, GLOW, glow=.9)
    # near legs arch over the shell
    for a, k, t in ((-.30, (-.60, 1.00), (-.80, .0)), (.14, (.10, 1.08), (-.08, .0)), (.50, (.98, 1.12), (1.04, .0)), (.80, (1.48, .90), (1.98, .0))):
        k2 = ((k[0] * .6 + t[0] * .4), k[1] * .58)
        s.stroke([(a, .66), ((a + k[0]) / 2, (.70 + k[1]) / 2 + .03), k], [.040, .036, .034], .30, DARK, tex="fib", k=5)
        s.stroke([k, k2, t], [.040, .026, .0015], .33, DARK, tex="seg", k=6, amt=.10, gloss=.7)
        d = 1 if t[0] > a else -1
        s.stroke([k, (k[0] + d * .05, k[1] + .06), (k[0] + d * .06, k[1] + .17)], [.026, .014, .001], .34, BONE)
    # reaping arm out front
    s.stroke([(-.66, .66), (-.82, .84), (-.94, 1.12)], [.055, .058, .038], .34, SKIN, tex="fib", k=6)
    s.stroke([(-.70, .74), (-.86, .94), (-.96, 1.16)], [.03, .045, .03], .37, DARK, tex="seg", k=4)
    blade(s, [(-.90, 1.12), (-1.16, 1.28), (-1.50, 1.20), (-1.76, .86), (-1.84, .52)], .07, .40)
    s.stroke([(-.92, 1.12), (-.82, 1.24), (-.66, 1.30)], [.03, .018, .001], .4, BONE)


def husk(s):
    """Was a person once, or is pretending. Gallops on its wrists."""
    f = .40
    s.stroke([(-.30, 1.08), (-.62, .92), (-.92, .84)], [.075, .05, .035], -.3, PALE, f, tex="fib", k=7)
    s.stroke([(-.92, .84), (-1.18, .74), (-1.42, .56), (-1.50, .44)], [.036, .040, .022, .024], -.28, PALE, f, tex="fib", k=7)
    blade(s, [(-.98, .82), (-1.34, .82), (-1.72, .62), (-1.98, .26)], .038, -.26, f)
    s.stroke([(.74, 1.04), (1.02, .82), (1.22, .60)], [.085, .07, .04], -.3, PALE, f, tex="fib", k=7)
    leg(s, [(1.22, .60), (1.50, .52), (1.78, .34), (1.90, .22)], [.042, .040, .020, .024], -.28, f, col=PALE, d=.5)
    # light in the hollow chest, ribs across it
    s.shape([(-.32, 1.10), (-.12, 1.14), (.14, 1.10), (.26, .98), (.10, .84), (-.14, .76), (-.34, .84)], -.06, (.10, .035, .02), .03, soft=.05)
    s.shape([(-.24, 1.04), (-.06, 1.08), (.10, 1.02), (.08, .92), (-.08, .86), (-.24, .91)], -.02, GLOW, .02, glow=.85, soft=.05)
    s.stroke([(.80, 1.06), (.56, 1.22), (.26, 1.28), (-.06, 1.24), (-.34, 1.16)], [.085, .060, .062, .085, .085], .02, PALE, tex="fib", k=6, amt=.14)
    for k in range(8):
        x = -.33 + k * .082
        d = (.38, .42, .42, .40, .36, .30, .24, .17)[k]
        y = 1.22 + .04 * np.sin(k / 7 * 3.1)
        s.stroke([(x, y), (x - .035, y - d * .5), (x + .005, y - d), (x + .05, y - d - .015)], [.020, .017, .013, .003], .08, PALE, tex="fib", k=3, gloss=.4)
    s.stroke([(-.30, .82), (-.14, .73), (.06, .79)], [.018, .024, .008], .08, PALE)
    for k in range(13):
        t = k / 12
        x, y = -.36 + 1.12 * t, 1.235 + .115 * np.sin(np.pi * (.12 + .80 * t)) - .11 * t
        s.stroke([(x, y - .01), (x + .035, y + .06 + .02 * np.sin(k * 2.1))], [.026, .004], .10, PALE, gloss=.4)
    # hanging skull, jaw gone, throat of feelers
    s.stroke([(-.32, 1.14), (-.50, 1.17), (-.66, 1.08)], [.075, .042, .04], .08, PALE, tex="fib", k=9, amt=.18)
    for k in range(7):
        x = -.70 - k * .030
        L = (.30, .42, .34, .48, .36, .28, .2)[k]
        s.stroke([(x, .97 - k * .012), (x + .03, .97 - L * .5), (x + .11 + .02 * k, .97 - L)], [.013, .011, .001], .10 + .01 * k, SKIN, gloss=.6)
    s.shape([(-.58, 1.14), (-.66, 1.22), (-.80, 1.21), (-.94, 1.10), (-1.03, .93), (-1.04, .84), (-.95, .89), (-.84, .93), (-.70, .94), (-.60, 1.02)],
            .16, PALE, .085, tex="pit", amt=.03, soft=.09, gloss=.45)
    s.shape([(-.82, 1.10), (-.91, 1.05), (-.95, .97), (-.86, .99), (-.80, 1.03)], .235, DARK, .005, soft=.02)
    s.stroke([(-.85, 1.055), (-.90, 1.005)], [.015, .010], .25, GLOW, glow=1)
    for k in range(6):
        x = -.74 - k * .048
        s.stroke([(x, .935 - k * .011), (x - .004, .895 - k * .013)], [.011, .002], .235, BONE)
    # near hind leg folded under the leap
    s.stroke([(.78, 1.04), (.60, .84), (.42, .64)], [.10, .078, .040], .14, PALE, tex="fib", k=8, amt=.16)
    leg(s, [(.42, .64), (.62, .52), (.86, .38), (.80, .18), (.70, .05)], [.040, .048, .022, .020, .022], .17, col=PALE, L=.2)
    # near arm: planted, a bone blade grown out through the elbow
    s.stroke([(-.26, 1.12), (-.12, .90), (-.04, .66)], [.095, .060, .034], .22, PALE, tex="fib", k=8, amt=.16)
    s.stroke([(-.04, .66), (-.20, .46), (-.40, .24), (-.48, .10)], [.036, .048, .024, .026], .25, PALE, tex="fib", k=8, amt=.16)
    blade(s, [(-.10, .56), (.10, .70), (.34, .72), (.62, .60), (.80, .40)], .050, .28)
    for k in range(4):
        s.stroke([(-.48, .11), (-.58 - k * .035, .13 - k * .015), (-.72 - k * .03 + (k == 3) * .3, .005)], [.016, .015, .002], .29 + k * .01, BONE, gloss=.6)


def coil(s):
    """Half centipede, half cobra. Pours along the ground, then stands up to kill."""
    f = .42
    body = [(1.98, .10), (1.62, .09), (1.22, .17), (.86, .14), (.50, .16), (.24, .36), (.20, .70), (.10, 1.04), (-.14, 1.34), (-.46, 1.46), (-.72, 1.36)]
    c = curve(body, 400)
    for k in range(15):          # far legs
        x, y = c[30 + k * 13]
        s.stroke([(x, y), (x + .06, y + .13), (x + .16, .0)], [.016, .014, .001], -.3, DARK, f)
    for (a, b, d) in (((-.10, 1.28), (-.55, 1.10), (-1.12, .62)), ((-.32, 1.42), (-.88, 1.52), (-1.62, 1.18))):
        s.stroke([a, ((a[0] + b[0]) / 2, a[1] - .12), b], [.045, .04, .028], -.3, SKIN, f)
        blade(s, [b, (b[0] - .22, b[1] + .08), ((b[0] + d[0]) / 2 - .12, (b[1] + d[1]) / 2 + .10), d], .045, -.28, f)
    s.stroke(body, [.006, .045, .072, .088, .108, .125, .130, .125, .112, .085, .062], 0, SKIN, tex="seg", k=30, amt=.13)
    # plates down the back, glow where they part
    for k in range(24):
        i = 60 + k * 13
        x, y = c[i]
        t = c[min(i + 6, 399)] - c[i - 6]
        t = t / np.hypot(*t)
        nrm = np.array([t[1], -t[0]])
        if nrm[0] < 0 and k > 9 or nrm[1] < 0:
            nrm = -nrm
        r = np.interp(i, [0, 100, 200, 300, 400], [.03, .085, .125, .125, .07])
        p = np.array([x, y])
        L = .07 + .10 * np.sin(k / 23 * np.pi) ** 2
        a, b = p - t * .055 + nrm * r * .15, p + t * .065 + nrm * r * .15
        s.shape([a, p - t * .075 + nrm * r * .85, p - t * (.10 + L * .6) + nrm * (r + L), p + t * .02 + nrm * r * 1.18, b], .085 + k * .0005, DARK, .035, soft=.035, sharp=True, tex="rays", k=22, amt=.12, gloss=.8)
        if k > 7:
            q = p - nrm * r * .28 - t * .02
            s.stroke([q - nrm * r * .38, q + t * .012, q + nrm * r * .38], [.002, .010, .002], .15, GLOW, glow=1)
    for k in range(15):          # near legs, a running wave
        x, y = c[36 + k * 13]
        w = .07 * np.sin(k * 1.15)
        s.stroke([(x, y - .02), (x - .02 + w, y + .10), (x - .08 + w * 1.6, .0)], [.020, .017, .001], .14, DARK, tex="seg", k=4, gloss=.7)
    # two near pairs of reapers
    for a, m, b, pts, w in (((-.02, 1.16), (-.10, .92), (-.36, .86), [(-.36, .86), (-.58, 1.00), (-.90, .90), (-1.12, .60), (-1.16, .34)], .055),
                            ((-.26, 1.38), (-.52, 1.12), (-.78, 1.16), [(-.78, 1.16), (-.98, 1.38), (-1.32, 1.38), (-1.62, 1.08), (-1.70, .78)], .065)):
        s.stroke([a, m, b], [.062, .050, .034], .20, SKIN, tex="fib", k=7, amt=.14)
        blade(s, pts, w, .24)
        s.stroke([b, (b[0] + .06, b[1] - .07), (b[0] + .17, b[1] - .10)], [.026, .016, .001], .24, BONE)
    # head opens like a flower
    for a, b, m in (((-.98, 1.72), (-1.22, 1.72), .030), ((-1.06, 1.44), (-1.32, 1.36), .030), ((-.92, 1.16), (-1.08, .98), .026)):
        s.shape([(-.66, 1.42), (a[0] + .12, a[1] + .05), b, (a[0] + .04, a[1] - .09)], .10, DARK, .045, soft=.04, tex="rays", k=26, amt=.10, gloss=.8)
    s.stroke([(-.68, 1.40), (-.80, 1.40), (-.88, 1.39)], [.055, .045, .010], .12, GLOW, glow=1)
    for k in range(5):
        s.stroke([(-.56, 1.46), (-.30, 1.62 + k * .05), (.02 + k * .05, 1.66 + k * .09)], [.013, .009, .001], .04, ASH)


def hopper(s):
    """All leg. Clears the front rank and lands blades first."""
    f = .40
    s.stroke([(.22, .98), (.62, 1.32), (.98, 1.74)], [.085, .075, .028], -.3, SKIN, f, tex="fib", k=7)
    leg(s, [(.98, 1.74), (1.10, 1.24), (1.16, .74), (1.36, .34), (1.30, .06)], [.030, .032, .018, .016, .016], -.28, f, L=.2, d=.8)
    s.stroke([(-.26, .98), (-.52, .80), (-.70, .86)], [.05, .036, .024], -.3, SKIN, f)
    blade(s, [(-.70, .86), (-.92, 1.04), (-1.24, .98), (-1.52, .68)], .038, -.28, f)
    # abdomen: a hanging ember
    s.stroke([(.06, .98), (.34, .92), (.62, .74), (.86, .50), (.96, .32)], [.08, .105, .10, .060, .004], -.05, SKIN, tex="seg", k=9, amt=.20)
    for k in range(6):
        t = k / 5
        x, y = .24 + .54 * t, .90 - .32 * t - .08 * t * t
        s.stroke([(x + .05, y + .07 - .02 * t), (x, y), (x - .055, y - .06)], [.002, .013 - .005 * t, .002], .075, GLOW, glow=1)
    # thorax and hood
    s.stroke([(.18, .98), (-.04, 1.06), (-.28, 1.04)], [.085, .125, .075], .02, SKIN, tex="fib", k=6)
    s.shape([(-.36, 1.10), (-.20, 1.24), (.04, 1.26), (.30, 1.13), (.58, .96), (.28, 1.00), (.02, 1.02), (-.20, .98)], .08, DARK, .09, tex="rays", k=34, amt=.07, soft=.09, gloss=.9)
    for k in range(4):
        x, y = -.10 + k * .13, 1.25 - k * .035
        s.stroke([(x, y), (x + .10, y + .08), (x + .24, y + .07)], [.024, .013, .001], .1, ASH)
    # narrow head, cluster of ember eyes, long feelers
    s.stroke([(-.26, 1.05), (-.40, 1.05)], [.06, .045], .05, SKIN)
    s.shape([(-.38, 1.14), (-.50, 1.18), (-.62, 1.10), (-.74, .90), (-.80, .70), (-.68, .84), (-.56, .93), (-.42, .98)], .10, DARK, .065, soft=.06, tex="rays", k=30, amt=.05, gloss=.9)
    for x, y, r in ((-.52, 1.09, .024), (-.575, 1.045, .018), (-.50, 1.035, .015), (-.615, .985, .012), (-.55, .995, .010)):
        s.stroke([(x, y), (x - .008, y - .006)], [r, r], .19, GLOW, glow=1)
    for a, b in (((-.40, .84), (-.66, .62)), ((-.46, .88), (-.80, .58))):
        s.stroke([(-.44, .96), a, b], [.022, .017, .001], .12, BONE)
    for k in range(2):
        s.stroke([(-.48, 1.16), (-.62, 1.60 - k * .1), (-.20, 1.98 - k * .12), (.42 + k * .16, 2.02 - k * .16)], [.013, .010, .007, .001], .06 - k * .3, ASH, k * .3, tex="rib", k=40, amt=.2)
    # the engine: near hind leg
    s.stroke([(.16, 1.00), (.34, 1.22), (.54, 1.52), (.68, 1.84)], [.105, .125, .075, .030], .18, SKIN, tex="fib", k=9, amt=.15)
    s.shape([(.22, 1.18), (.38, 1.42), (.58, 1.74), (.69, 1.92), (.56, 1.62), (.48, 1.38), (.38, 1.16)], .28, DARK, .035, soft=.04, tex="rays", k=20, amt=.12, gloss=.9)
    s.stroke([(.68, 1.84), (.76, 1.50), (.74, 1.08), (.70, .70)], [.034, .036, .024, .018], .22, SKIN, tex="fib", k=6)
    for k in range(9):
        y = 1.62 - k * .10
        x = np.interp(y, [.70, 1.08, 1.50, 1.84], [.70, .74, .76, .68])
        s.stroke([(x + .015, y), (x + .055, y + .02), (x + .12, y + .075)], [.014, .010, .001], .23, BONE)
    leg(s, [(.70, .70), (.80, .44), (.70, .20), (.56, .05)], [.020, .022, .016, .020], .24, L=.26)
    # blades
    s.stroke([(-.18, 1.02), (-.32, .78), (-.52, .66)], [.062, .046, .030], .24, SKIN, tex="fib", k=7)
    blade(s, [(-.52, .66), (-.76, .80), (-1.10, .74), (-1.38, .46), (-1.46, .22)], .052, .28)
    s.stroke([(-.02, .98), (-.10, .70), (.02, .50), (-.08, .28), (-.14, .02)], [.045, .030, .022, .015, .002], .16, SKIN, tex="fib", k=6)


def shroud(s):
    """A torn sail with knives in it. In dust you only see the light and the shape."""
    f = .40
    for k, (x, L) in enumerate(((.34, .5), (.62, .4))):
        leg(s, [(x, .95), (x + .34, .74), (x + .30, .40), (x + .62, .10)], [.05, .036, .020, .018], -.35, f, L=.2, d=.8)
    # far wing, raised
    s.shape([(-.22, 1.42), (-.44, 1.92), (-.92, 2.34), (-.70, 1.98), (-.62, 1.74), (-.88, 1.80), (-.66, 1.52), (-.72, 1.34), (-.44, 1.32)], -.32, ASH, .02, f, tex="rays", k=22, amt=.5, soft=.03)
    # trailing membrane in tatters
    s.shape([(-.24, 1.48), (.12, 1.62), (.56, 1.62), (1.02, 1.74), (1.62, 1.66), (1.96, 1.78), (1.58, 1.48), (1.86, 1.40), (1.40, 1.26), (1.72, 1.08), (1.24, 1.04), (1.44, .78),
             (1.02, .84), (1.06, .56), (.78, .74), (.64, .52), (.50, .78), (.22, .84), (-.02, 1.0)], -.14, ASH, .06, tex="rays", k=46, amt=.55, soft=.10, gloss=.25)
    for a, b in (((.60, 1.52), (1.90, 1.75)), ((.62, 1.36), (1.80, 1.38)), ((.58, 1.22), (1.66, 1.08)), ((.52, 1.10), (1.36, .78)), ((.42, .98), (1.00, .56))):
        s.stroke([(-.10, 1.34), a, b], [.034, .018, .002], -.06, DARK, tex="rib", k=14, amt=.12, gloss=.6)
    # thin body, ember line down the sternum
    s.stroke([(.46, .92), (.20, 1.04), (-.06, 1.26), (-.26, 1.42)], [.055, .060, .105, .080], .04, SKIN, tex="fib", k=7, amt=.13)
    for k in range(5):
        x, y = -.24 + k * .085, 1.30 - k * .072
        s.stroke([(x + .035, y + .06), (x, y), (x + .005, y - .05)], [.002, .012, .002], .16, GLOW, glow=1)
    # cowl with a hooked beak in its shadow
    s.stroke([(-.24, 1.40), (-.42, 1.44), (-.58, 1.36)], [.075, .05, .045], .06, SKIN)
    s.shape([(-.62, 1.40), (-.74, 1.34), (-.88, 1.18), (-.95, .96), (-.86, 1.08), (-.74, 1.18), (-.62, 1.22)], .10, BONE, .05, soft=.05, gloss=.8, tex="rays", k=20, amt=.06)
    s.shape([(-.90, 1.36), (-.78, 1.54), (-.56, 1.64), (-.28, 1.60), (.02, 1.68), (.36, 1.62), (.06, 1.50), (-.12, 1.34), (-.24, 1.18), (-.40, 1.10), (-.48, 1.28), (-.64, 1.38)],
            .14, DARK, .09, tex="rays", k=30, amt=.12, soft=.09, gloss=.7)
    s.stroke([(-.60, 1.335), (-.70, 1.325), (-.78, 1.275)], [.002, .015, .002], .24, GLOW, glow=1)
    # near leg
    s.stroke([(.44, .96), (.22, .82), (.06, .66)], [.085, .060, .034], .10, SKIN, tex="fib", k=7)
    leg(s, [(.06, .66), (.22, .46), (.20, .24), (.06, .05)], [.034, .036, .018, .020], .13, L=.24)
    # near wing-arm: three folding knives with rags between
    s.stroke([(-.14, 1.36), (-.20, 1.08), (-.40, .90)], [.075, .050, .034], .22, SKIN, tex="fib", k=7, amt=.14)
    s.shape([(-.40, .92), (-.80, 1.00), (-1.26, .82), (-1.02, .74), (-1.12, .52), (-.84, .60), (-.76, .34), (-.60, .56), (-.42, .66)], .22, ASH, .03, tex="rays", k=26, amt=.5, soft=.04, gloss=.25)
    for m, t, w in (((-.92, 1.06), (-1.72, .66), .040), ((-.86, .88), (-1.44, .34), .036), ((-.70, .72), (-.98, .14), .030)):
        blade(s, [(-.40, .91), ((m[0] - .40) / 2, (m[1] + .93) / 2 + .02), m, ((m[0] + t[0]) / 2 - .05, (m[1] + t[1]) / 2 + .05), t], w, .27)


ALL = {"stalker": stalker, "shieldback": shieldback, "husk": husk, "coil": coil, "hopper": hopper, "shroud": shroud}


def draw(n):
    s = Sketch(sum(map(ord, n)))
    ALL[n](s)
    return n, s.render(.6), s.id > 0


NOTES = {
    "stalker": ("Stalker", "Starved sprinter. A blank blade for a face, hands full of knives."),
    "shieldback": ("Shieldback", "Knife-edged shell on stilts. No face, only light under the rim."),
    "husk": ("Husk", "Bone and sinew, galloping on its wrists. An ember in an empty ribcage."),
    "coil": ("Coil", "Pours along the ground, then rears up to strike with four blades."),
    "hopper": ("Hopper", "All leg. Clears the front rank and lands blades first."),
    "shroud": ("Shroud", "A torn sail with knives in it. In dust you see only shape and light."),
}


def board(ims, masks, brother, path):
    """Numbered cards, then every silhouette at one scale beside a Brother."""
    font = lambda n: ImageFont.truetype(os.path.join(HERE, "..", "fonts", "BarlowCondensed-Bold.ttf"), n)
    cw, g, top = 1240, 24, 44
    ch = int(ims["stalker"].height * cw / ims["stalker"].width)
    text, strip = 130, 370
    out = Image.new("RGB", (2 * cw + 3 * g, top + 3 * (ch + text + g) + strip), (24, 26, 27))
    d = ImageDraw.Draw(out)
    for i, n in enumerate(ALL):
        x, y = g + i % 2 * (cw + g), top + i // 2 * (ch + text + g)
        out.paste(ims[n].resize((cw, ch), Image.LANCZOS), (x, y))
        d.text((x, y + ch + 10), f"{i + 1}  {NOTES[n][0].upper()}", font=font(58), fill=(255, 138, 79))
        d.text((x, y + ch + 76), NOTES[n][1], font=font(36), fill=(222, 226, 224))
    base, px = out.height - 60, 88       # pixels per metre in the strip
    a = np.asarray(Image.open(brother).convert("RGBA").split()[3]) > 200
    ys, xs = np.where(a[:int(a.shape[0] * .985)])
    a = Image.fromarray((a[ys.min():ys.max(), xs.min():xs.max()] * 255).astype("uint8"))
    a = a.resize((int(a.width * 2.4 * px / a.height), int(2.4 * px)), Image.LANCZOS)
    step = (out.width - 2 * g - a.width) / 6
    out.paste((96, 190, 190), (g + 10, base - a.height), a)
    d.text((g + 10, base + 8), "BROTHER", font=font(34), fill=(96, 190, 190))
    for i, n in enumerate(ALL):
        m = masks[n]
        x0 = np.where(m.any(0))[0]
        m = m[:int(H * PPM) + 2, x0.min():x0.max()]
        im = Image.fromarray((m * 255).astype("uint8")).resize((int(m.shape[1] * px / PPM), int(m.shape[0] * px / PPM)), Image.LANCZOS)
        x = int(g + a.width + 30 + i * step + (step - im.width) / 2)
        out.paste((222, 226, 224), (x, base - im.height), im)
        d.text((x + im.width // 2 - 40, base + 8), NOTES[n][0].upper(), font=font(34), fill=(222, 226, 224))
    out.save(path)


if __name__ == "__main__":
    out, brother = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    ims, masks = {}, {}
    with ProcessPoolExecutor(3) as ex:
        for n, im, m in ex.map(draw, ALL):
            ims[n], masks[n] = im, m
            im.save(f"{out}/{n}.png")
    board(ims, masks, brother, f"{out}/grunt_options.png")
