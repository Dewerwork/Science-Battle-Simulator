"""Development sketches for the chosen Grunt, the Hopper.

    python hopper.py outdir brother_side.png
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from grunts import ASH, BONE, DARK, GLOW, HERE, SKIN, blade
from paint import H, PPM, Sketch

A = np.array


# ------------------------------------------------------------ side-on parts
def body(s, alpha=False):
    """Abdomen, thorax, hood and head, in the standing position."""
    s.stroke([(.06, .98), (.34, .92), (.62, .74), (.86, .50), (.98, .28)], [.075, .10, .095, .055, .003], -.05, SKIN, tex="seg", k=9, amt=.20)
    for k in range(7):          # slates over the abdomen, ember showing where they part
        t = k / 6
        x, y = .20 + .60 * t, .955 - .30 * t - .13 * t * t
        r = .105 - .055 * t
        s.shape([(x - .05, y + r * .15), (x - .015, y + r), (x + .10, y + r * 1.05 - .02), (x + .185 - .03 * t, y + r * .62 - .05), (x + .10, y + r * .1 - .02)],
                .03 + .002 * k, DARK, .035, soft=.04, tex="rays", k=24, amt=.10, gloss=.8)
        s.stroke([(x + .02, y + .02), (x - .015, y - .045), (x - .05, y - .095 + .03 * t)], [.002, .0125 - .005 * t, .002], .085, GLOW, glow=1)
    for k in range(3):          # sting: three needles, not one
        s.stroke([(.93, .37), (1.02 + k * .03, .24 + k * .03), (1.08 + k * .06, .10 + k * .07)], [.016, .010, .001], .0, BONE, gloss=.6)
    s.stroke([(.18, .98), (-.04, 1.06), (-.28, 1.04)], [.085, .120, .070], .02, SKIN, tex="fib", k=6)
    for k in range(3):          # gill cuts behind the shoulder
        s.stroke([(-.02 + k * .06, 1.00 - k * .012), (-.03 + k * .06, .955 - k * .012), (-.01 + k * .06, .915 - k * .010)], [.002, .009, .002], .15, GLOW, glow=1)
    # hood in three swept blades
    s.shape([(.02, 1.18), (.26, 1.15), (.52, 1.06), (.82, 1.02), (.50, .97), (.24, 1.00), (.04, 1.04)], .06, DARK, .05, tex="rays", k=34, amt=.09, soft=.05, gloss=.9)
    s.shape([(-.16, 1.24), (.06, 1.27), (.32, 1.19), (.62, 1.17), (.32, 1.08), (.06, 1.05), (-.12, 1.06)], .09, DARK, .06, tex="rays", k=34, amt=.09, soft=.06, gloss=.9)
    s.shape([(-.36, 1.12), (-.24, 1.25), (-.04, 1.33), (.26, 1.36), (.02, 1.22), (-.08, 1.08), (-.22, 1.00)], .12, DARK, .06, tex="rays", k=34, amt=.09, soft=.06, gloss=.9)
    for k in range(5 if alpha else 3):
        x, y = -.10 + k * .11, 1.33 - k * .045
        L = (.42, .62, .56, .44, .32)[k] if alpha else .17
        w = 1.6 if alpha else 1
        s.stroke([(x, y - .03), (x + L * .30, y + L * .55), (x + L * .95, y + L * .95)], [.024 * w, .016 * w, .001], .085, BONE if alpha else ASH, tex="rib", k=8, amt=.10)
    # neck and head: a long mask, jaw split into side blades
    s.stroke([(-.24, 1.06), (-.40, 1.06)], [.06, .05], .05, SKIN, tex="seg", k=3)
    s.stroke([(-.44, .98), (-.56, .84), (-.72, .66), (-.70, .56)], [.030, .026, .013, .001], .08, DARK, gloss=.8)
    for k in range(5):
        t = k / 4
        s.stroke([(-.52 - .16 * t, .885 - .19 * t), (-.545 - .15 * t, .835 - .18 * t)], [.010, .001], .10, BONE)
    s.shape([(-.36, 1.15), (-.48, 1.19), (-.61, 1.12), (-.73, .94), (-.82, .72), (-.84, .60), (-.72, .78), (-.60, .91), (-.46, .97), (-.38, 1.02)],
            .10, DARK, .065, soft=.06, tex="rays", k=30, amt=.05, gloss=.9)
    s.stroke([(-.42, 1.17), (-.56, 1.13), (-.68, .99)], [.010, .017, .003], .16, DARK, tex="rib", k=9, amt=.10, gloss=.9)
    for x, y, r in ((-.53, 1.075, .021), (-.585, 1.02, .017), (-.635, .955, .013), (-.675, .89, .009)):
        s.stroke([(x + .010, y + .008), (x - .010, y - .012)], [r, r * .7], .18, GLOW, glow=1)
    # feelers: whips with barbs
    for k in range(2):
        cut = alpha and k == 0  # the Alpha has lost one
        p = [(-.47, 1.17), (-.60, 1.50 - k * .08), (-.36, 1.86 - k * .10), (.12, 1.98 - k * .12), (.62, 1.90 - k * .12)]
        s.stroke(p[:3] if cut else p, [.016, .012, .010] if cut else [.016, .012, .010, .007, .001], .09 - k * .35, ASH, k * .3, tex="rib", k=16 if cut else 44, amt=.2)
        if cut:
            for d in ((-.05, .05), (.0, .07), (.05, .03)):
                s.stroke([(-.36, 1.86), (-.36 + d[0], 1.86 + d[1])], [.007, .001], .09, BONE)


def hind(s, hip, knee, ankle, toe, base, far=0.0, side=1, alpha=False):
    """Great jumping leg. side: which side of the thigh the plate sits on."""
    hip, knee, ankle, toe = (A(p, float) for p in (hip, knee, ankle, toe))
    d = knee - hip
    n = A([-d[1], d[0]]) / np.hypot(*d) * side
    at = lambda t, o: hip + d * t + n * o
    s.stroke([at(0, 0), at(.26, .012), at(.62, .010), at(1, 0)], [.100, .118, .066, .030], base, SKIN, far, tex="fib", k=9, amt=.15)
    s.shape([at(.08, .05), at(.30, .125), at(.62, .100), at(1.0, .045), at(1.14, .05), at(.98, .0), at(.66, .018), at(.34, .015)], base + .10, DARK, .035, far, soft=.04, tex="rays", k=24, amt=.12, gloss=.9)
    for k in range(4 if alpha else 2):
        p = at(.42 + k * .16, .10 - k * .012)
        L = .17 if alpha else .10
        s.stroke([p, p + n * L * .5 + d / np.hypot(*d) * L * .5, p + n * L * .6 + d / np.hypot(*d) * L * 1.2], [.018, .011, .001], base + .09, BONE, far)
    e = ankle - knee
    m = A([-e[1], e[0]]) / np.hypot(*e) * -side
    q = lambda t, o: knee + e * t + m * o
    s.stroke([q(0, 0), q(.28, .030), q(.65, .018), q(1, 0)], [.034, .037, .024, .017], base + .04, SKIN, far, tex="fib", k=6)
    s.stroke([q(.03, -.012), q(.28, .008), q(.60, .0)], [.012, .024, .003], base + .06, DARK, far, gloss=.9)
    for k in range(10 if alpha else 8):
        t = .16 + k * .083
        L = .13 if alpha else .095
        if t < .97:
            s.stroke([q(t, .035), q(t + .02, .035 + L * .5), q(t - .03, .035 + L)], [.014, .010, .001], base + .05, BONE, far)
    f = toe - ankle
    s.stroke([ankle, ankle + f * .4 + m * .06, toe], [.019, .021, .017], base + .05, SKIN, far, tex="seg", k=4, amt=.12)
    u = f / np.hypot(*f)
    for k in range(3):
        a = (-.5, 0, .45)[k]
        v = A([u[0] * np.cos(a) - u[1] * np.sin(a), u[0] * np.sin(a) + u[1] * np.cos(a)])
        tip = toe + v * (.20 - .02 * k)
        tip[1] = max(tip[1], .004) if toe[1] > 0 else tip[1]
        s.stroke([toe, toe + v * .10 + m * .015, tip], [.016, .013, .001], base + .06, BONE, far)


def arm(s, sh, el, wr, pts, w, base, far=0.0, alpha=False):
    s.stroke([sh, el, wr], [.062, .048, .030], base, SKIN, far, tex="fib", k=7, amt=.14)
    mid = (A(el) + A(wr)) / 2
    s.shape([A(el) + (.05, .02), mid + (.02, .05), A(wr) + (-.02, .045), A(wr) + (.0, -.01), mid + (.0, -.012), A(el) + (.02, -.03)], base + .045, DARK, .02, far, soft=.02, gloss=.8)
    blade(s, pts, w, base + .04, far)
    from paint import curve
    c = curve(pts, 100)
    s.stroke([c[4], c[24] + (0, w * .25), c[52] + (0, w * .15)], [w * .30, w * .36, .002], base + .04 + w * .72, DARK, far, gloss=.9)
    if alpha:                   # serrations along the inside edge
        for k in range(9):
            i = 26 + k * 7
            t = c[i + 1] - c[i - 1]
            t = t / np.hypot(*t)
            nn = A([-t[1], t[0]])
            r = w * np.interp(i / 100, [0, .25, .5, .75, 1], [.55, 1, .85, .5, .0])
            p = c[i] + nn * r * .75
            s.stroke([p, p + nn * .055 - t * .03], [.016, .001], base + .05, BONE, far, gloss=.7)


def midleg(s, pts, base, far=0.0):
    s.stroke(pts, [.044, .030, .024, .016, .002], base, SKIN, far, tex="fib", k=6)
    s.stroke([pts[1], (A(pts[1]) + A(pts[2])) / 2 + (-.012, 0), pts[2]], [.006, .020, .004], base + .02, DARK, far, gloss=.8)


def standing(s, alpha=False):
    w = .070 if alpha else .054
    hind(s, (.22, .98), (.96, 1.72), (1.20, .46), (1.12, .04), -.32, .40, 1, alpha)
    arm(s, (-.26, .98), (-.50, .80), (-.70, .88), [(-.70, .88), (-.92, 1.08), (-1.24, 1.02), (-1.52, .72), (-1.60, .50)], w * .8, -.30, .38, alpha)
    midleg(s, [(.04, .96), (-.18, .72), (-.30, .50), (-.36, .24), (-.44, .01)], -.28, .40)
    body(s, alpha)
    hind(s, (.16, 1.00), (.66, 1.86), (.74, .50), (.56, .04), .18, 0, 1, alpha)
    midleg(s, [(-.02, .98), (-.08, .70), (.04, .48), (-.06, .26), (-.12, .01)], .17)
    arm(s, (-.18, 1.02), (-.32, .78), (-.54, .68), [(-.54, .68), (-.78, .84), (-1.12, .78), (-1.40, .48), (-1.48, .22)], w, .24, 0, alpha)


def leaping(s, alpha=False, move=(0, 0), k=1.0, depth=0.0, haze=0.0, lift=.62):
    """Full stretch: hind legs still straight from the push, blades thrown up."""
    w = .070 if alpha else .054
    M = A(move, float)
    here = lambda rot=0.0: s.place(k, rot, (0, .0), M + (0, lift * k), depth, haze)
    here()
    hind(s, (.20, .92), (.98, .84), (1.60, .30), (1.86, -.02), -.32, .40, 1, alpha)
    arm(s, (-.22, 1.10), (-.44, 1.30), (-.62, 1.48), [(-.62, 1.48), (-.90, 1.60), (-1.24, 1.48), (-1.48, 1.16), (-1.52, .92)], w * .85, -.30, .38, alpha)
    midleg(s, [(.02, .94), (-.16, .72), (.02, .56), (.16, .42), (.28, .22)], -.28, .40)
    here(-.16)
    body(s, alpha)
    here()
    hind(s, (.16, .98), (.90, 1.10), (1.52, .66), (1.84, .42), .18, 0, 1, alpha)
    midleg(s, [(-.02, .96), (-.12, .72), (.04, .60), (.20, .44), (.34, .30)], .17)
    arm(s, (-.18, 1.08), (-.24, 1.36), (-.42, 1.54), [(-.42, 1.54), (-.66, 1.78), (-1.04, 1.76), (-1.38, 1.46), (-1.50, 1.12)], w, .24, 0, alpha)
    s.place()


# ------------------------------------------------------------ the cards
def side(s):
    standing(s)


def alpha(s):
    standing(s, True)


def leap(s):
    leaping(s, move=(.02, -.10))


def pair(s, f):
    for sg in (1, -1):
        f(lambda pts: [(sg * x, y) for x, y in pts], sg)


def front_back(s):
    # ---- front, left of the card
    s.place(move=(-1.12, 0))

    def legs(m, sg):
        s.stroke(m([(.12, .98), (.26, 1.36), (.40, 1.68), (.46, 1.88)]), [.09, .095, .055, .028], -.20, SKIN, .12, tex="fib", k=8)
        s.shape(m([(.16, 1.08), (.33, 1.34), (.47, 1.68), (.50, 2.00), (.40, 1.72), (.24, 1.40)]), -.12, DARK, .03, .10, soft=.035, tex="rays", k=22, amt=.12, gloss=.9)
        s.stroke(m([(.46, 1.88), (.60, 1.46), (.66, .92), (.62, .46), (.56, .06)]), [.032, .034, .024, .017, .018], -.14, SKIN, .08, tex="fib", k=6)
        for k in range(8):
            y = 1.62 - k * .125
            x = np.interp(y, [.46, .92, 1.46, 1.88], [.62, .66, .60, .46])
            s.stroke(m([(x + .02, y), (x + .06, y + .02), (x + .11, y + .07)]), [.013, .009, .001], -.12, BONE, .05)
        for a in (-.10, .0, .11):
            s.stroke(m([(.56, .06), (.57 + a, .045), (.58 + a * 1.7, .0)]), [.016, .013, .001], -.10, BONE)
        s.stroke(m([(.06, 1.14), (.20, 1.50), (.36, 1.84), (.62, 2.02), (.86, 1.98)]), [.015, .012, .010, .006, .001], -.10, ASH, .1, tex="rib", k=36, amt=.2)
        s.stroke(m([(.09, .94), (.27, .74), (.31, .50), (.27, .26), (.31, .01)]), [.044, .032, .024, .016, .002], -.05, SKIN, tex="fib", k=6)
        s.shape(m([(.0, 1.30), (.12, 1.33), (.30, 1.27), (.42, 1.34), (.34, 1.16), (.20, 1.05), (.04, 1.04)]), .02, DARK, .06, soft=.06, tex="rays", k=30, amt=.09, gloss=.9)
        s.stroke(m([(.12, 1.00), (.30, .84), (.36, .70)]), [.062, .048, .030], .06, SKIN, tex="fib", k=7, amt=.14)
        blade(s, m([(.36, .70), (.52, .86), (.68, .74), (.66, .44), (.52, .20)]), .05, .12)
        s.stroke(m([(.38, .73), (.52, .855), (.63, .74)]), [.014, .017, .002], .165, DARK, gloss=.9)
    s.stroke([(0, .92), (0, .74), (0, .52), (0, .36)], [.07, .10, .07, .003], -.12, SKIN, .1, tex="seg", k=7, amt=.2)
    pair(s, legs)
    s.stroke([(0, 1.18), (0, 1.00), (0, .86)], [.09, .13, .07], .0, SKIN, tex="fib", k=8)
    s.shape([(0, .70), (.060, .82), (.098, 1.00), (.085, 1.14), (.03, 1.22), (0, 1.20), (-.03, 1.22), (-.085, 1.14), (-.098, 1.00), (-.060, .82)], .14, DARK, .08, soft=.075, tex="rays", k=26, amt=.05, gloss=.9)
    s.stroke([(0, 1.19), (0, 1.0), (0, .74)], [.012, .016, .002], .21, DARK, tex="rib", k=12, amt=.10, gloss=.9)

    def face(m, sg):
        for x, y, r in ((.052, 1.075, .021), (.058, 1.010, .017), (.050, .950, .013), (.038, .895, .009)):
            s.stroke(m([(x + .007, y + .009), (x - .006, y - .010)]), [r, r * .7], .235, GLOW, glow=1)
        s.stroke(m([(.075, .90), (.085, .74), (.035, .60), (.008, .55)]), [.026, .024, .014, .001], .13, DARK, gloss=.8)
        for k in range(4):
            s.stroke(m([(.066 - k * .010, .80 - k * .055), (.036 - k * .008, .775 - k * .055)]), [.010, .001], .16, BONE)
    pair(s, face)
    # ---- back, right of the card
    s.place(move=(1.12, 0))

    def rear(m, sg):
        s.stroke(m([(.06, 1.14), (.20, 1.50), (.36, 1.84), (.62, 2.02), (.86, 1.98)]), [.015, .012, .010, .006, .001], -.30, ASH, .25, tex="rib", k=36, amt=.2)
        blade(s, m([(.36, .70), (.52, .86), (.68, .74), (.66, .44), (.52, .20)]), .045, -.28, .38)
        s.stroke(m([(.09, .94), (.27, .74), (.31, .50), (.27, .26), (.31, .01)]), [.044, .032, .024, .016, .002], -.22, SKIN, .3, tex="fib", k=6)
        s.shape(m([(.0, 1.36), (.10, 1.34), (.30, 1.27), (.42, 1.34), (.34, 1.14), (.18, 1.02), (.0, 1.00)]), -.04, DARK, .06, soft=.06, tex="rays", k=30, amt=.09, gloss=.9)
        s.stroke(m([(.12, .96), (.26, 1.34), (.40, 1.68), (.46, 1.88)]), [.105, .115, .060, .028], .08, SKIN, tex="fib", k=9, amt=.15)
        s.shape(m([(.10, 1.02), (.18, 1.38), (.36, 1.74), (.50, 2.02), (.48, 1.74), (.36, 1.40), (.24, 1.10)]), .17, DARK, .035, soft=.04, tex="rays", k=22, amt=.12, gloss=.9)
        s.stroke(m([(.46, 1.88), (.60, 1.46), (.66, .92), (.62, .46), (.56, .06)]), [.034, .037, .026, .018, .019], .12, SKIN, tex="fib", k=6)
        for k in range(8):
            y = 1.62 - k * .125
            x = np.interp(y, [.46, .92, 1.46, 1.88], [.62, .66, .60, .46])
            for o in (-1, 1):
                s.stroke(m([(x + o * .018, y), (x + o * .05, y + .02), (x + o * .085, y + .065)]), [.013, .009, .001], .14, BONE)
        for a in (-.10, .0, .11):
            s.stroke(m([(.56, .06), (.57 + a, .045), (.58 + a * 1.7, .0)]), [.016, .013, .001], .16, BONE)
    pair(s, rear)
    s.stroke([(0, 1.08), (0, .92), (0, .70), (0, .48), (0, .28)], [.10, .125, .115, .070, .004], .10, SKIN, tex="seg", k=8, amt=.2)
    for k in range(6):
        t = k / 5
        y, r = 1.02 - .60 * t, .128 - .062 * t
        s.shape([(0, y + .09), (r * .8, y + .06), (r * 1.08, y - .02), (r * .55, y - .035), (0, y - .10), (-r * .55, y - .035), (-r * 1.08, y - .02), (-r * .8, y + .06)], .215 + .012 * k, DARK, .035, soft=.04, tex="rays", k=22, amt=.10, gloss=.8)
        for sg in (1, -1):
            s.stroke([(sg * r * 1.02, y - .012), (sg * r * .72, y - .046), (sg * r * .34, y - .068)], [.002, .010, .002], .262 + .012 * k, GLOW, glow=1)
    for a in (-.05, 0, .05):
        s.stroke([(a * .4, .36), (a, .22), (a * 1.7, .10)], [.014, .010, .001], .2, BONE)
    for y, L in ((1.26, .16), (1.17, .13), (1.10, .10)):
        s.stroke([(0, y), (.0, y + L * .6), (.0, y + L)], [.026, .014, .001], .10, ASH, tex="rib", k=5, amt=.1)
    s.place()


def head(s):
    """Close-up, drawn straight at size."""
    # neck and hood behind
    s.stroke([(2.1, 1.50), (1.45, 1.62), (.95, 1.66)], [.42, .34, .26], -.30, SKIN, tex="seg", k=5, amt=.14)
    for k in range(6):
        s.stroke([(1.95, 1.22 + k * .10), (1.35, 1.40 + k * .075), (.82, 1.47 + k * .06)], [.035, .030, .022], -.02 + .012 * min(k, 5 - k), SKIN, tex="fib", k=5, amt=.2)
    for k in range(3):
        s.stroke([(1.30 + k * .20, 1.62), (1.24 + k * .20, 1.46), (1.30 + k * .20, 1.30)], [.004, .026, .004], .12, GLOW, glow=1)
    s.shape([(.86, 1.95), (1.20, 2.28), (1.72, 2.46), (2.4, 2.55), (2.4, 1.95), (1.90, 1.86), (1.34, 1.78)], .02, DARK, .16, tex="rays", k=60, amt=.06, soft=.16, gloss=.9)
    # far jaw blade and feelers
    s.stroke([(.10, 1.02), (-.42, .82), (-.86, .52), (-1.02, .22)], [.09, .085, .055, .002], -.25, DARK, .3, gloss=.8)
    s.stroke([(.34, 2.12), (.14, 2.45), (.10, 2.80)], [.07, .05, .045], -.24, ASH, .3, tex="rib", k=11, amt=.16)
    # palps and mouth strands
    for k in range(6):
        x = .16 - k * .13
        L = (.55, .72, .60, .78, .55, .42)[k]
        s.stroke([(x, 1.10 - k * .055), (x + .05, 1.10 - k * .055 - L * .5), (x + .16, 1.10 - k * .055 - L)], [.035, .026, .002], -.10 + .01 * k, SKIN, tex="seg", k=9, amt=.14)
    # the mask: stacked plates, longest at the muzzle
    s.shape([(.98, 1.86), (.66, 2.12), (.26, 2.10), (-.18, 1.84), (-.62, 1.40), (-1.04, .84), (-1.30, .34), (-1.36, .10), (-1.02, .50), (-.62, .88), (-.16, 1.10), (.34, 1.20), (.78, 1.36), (1.0, 1.58)],
            .05, DARK, .24, soft=.26, tex="rays", k=70, amt=.03, gloss=.9)
    s.shape([(1.06, 1.92), (.80, 2.24), (.40, 2.26), (.02, 2.06), (.22, 1.98), (.52, 1.86), (.84, 1.74)], .24, DARK, .10, soft=.10, tex="rays", k=46, amt=.09, gloss=.9)
    s.shape([(1.02, 1.60), (.82, 1.70), (.48, 1.62), (.16, 1.40), (-.06, 1.16), (.24, 1.20), (.62, 1.30), (.90, 1.40)], .24, DARK, .09, soft=.09, tex="rays", k=50, amt=.10, gloss=.8)
    s.stroke([(.30, 2.10), (-.06, 1.92), (-.44, 1.58), (-.80, 1.14), (-1.12, .62)], [.030, .055, .048, .034, .004], .24, DARK, tex="rib", k=17, amt=.12, gloss=.9)
    # ember eyes, each in its own socket
    for x, y, r in ((.16, 1.70, .088), (-.115, 1.475, .070), (-.345, 1.225, .054), (-.540, .985, .038)):
        s.stroke([(x + .035, y + .035), (x - .035, y - .045)], [r * 1.42, r * 1.20], .235, (.05, .03, .03), gloss=.9)
        s.stroke([(x + .028, y + .028), (x - .024, y - .032)], [r * .98, r * .78], .315, GLOW, glow=.95)
        s.stroke([(x + .05 + r * .7, y + r * 1.0), (x - .02, y + r * 1.18), (x - .07 - r * .6, y + r * .5)], [.012, .030, .006], .33, DARK, gloss=.9)
    for a, b, c in (((.52, 1.93), (.44, 1.80), (.30, 1.86)), ((-.72, .90), (-.86, .72), (-.98, .50)), ((.60, 1.52), (.42, 1.44), (.24, 1.30))):
        s.stroke([a, b, c], [.002, .011, .002], .40, GLOW, glow=.9)
    # near jaw: a side-hinged blade with hooked teeth
    s.stroke([(.70, 1.32), (.36, 1.08), (-.10, .82), (-.54, .48), (-.80, .14), (-.82, -.04)], [.115, .120, .100, .075, .040, .002], .28, DARK, tex="fib", k=5, amt=.06, gloss=.9)
    s.stroke([(.70, 1.30), (.66, 1.26)], [.13, .11], .33, SKIN, tex="rib", k=2, amt=.1)
    for k in range(9):
        t = k / 8
        x, y = np.interp(t, [0, .35, .7, 1], [.20, -.14, -.52, -.76]), np.interp(t, [0, .35, .7, 1], [1.05, .88, .57, .24])
        L = (.10, .17, .13, .20, .14, .19, .13, .15, .09)[k]
        s.stroke([(x, y), (x - L * .75, y + L * .22), (x - L * 1.15, y - L * .25)], [.030, .021, .001], .30, BONE, tex="fib", k=2, amt=.05, gloss=.7)
    # near feeler root
    s.stroke([(.50, 2.16), (.36, 2.42), (.30, 2.85)], [.095, .062, .052], .30, ASH, tex="rib", k=12, amt=.16)
    s.stroke([(.54, 2.12), (.48, 2.22)], [.125, .110], .28, SKIN, tex="rib", k=2, amt=.12)
    for k in range(4):
        s.stroke([(.86 + k * .13, 2.13 + k * .045), (1.02 + k * .15, 2.34 + k * .05), (1.30 + k * .17, 2.46 + k * .06)], [.050, .034, .002], .20 - k * .02, BONE, tex="rib", k=8, amt=.10, gloss=.6)


def pack(s):
    """How they read as a wave: some down, some in the air."""
    for k, x, dep, hz, up in ((.50, 1.45, -3.0, .62, .75), (.52, -.55, -2.8, .60, 0), (.58, .55, -2.4, .50, 1.05), (.74, -1.25, -1.6, .30, .55), (.80, 1.20, -1.2, .20, 0)):
        if up:
            leaping(s, move=(x, 0), k=k, depth=dep, haze=hz, lift=up / k * .75)
        else:
            s.place(k, 0, (0, 0), (x, 0), dep, hz)
            standing(s)
    s.place()
    leaping(s, move=(.05, 0), k=.98, lift=.42)


CARDS = {
    "side": (side, "The Grunt", "Hood of swept blades, ember belly, jaw split into side knives."),
    "front_back": (front_back, "Front and back", "Knees rise above the head. Slates part to show the light."),
    "head": (head, "Head", "A long mask with four ember eyes a side, each smaller than the last."),
    "leap": (leap, "Leap", "Hind legs still straight from the push, both blades thrown up."),
    "alpha": (alpha, "The Alpha", "One feeler bitten off, serrated blades, a crown of bone spines."),
    "pack": (pack, "The pack", "Half on the ground, half in the air, so the wave has height."),
}


def draw(n):
    s = Sketch(sum(map(ord, n)))
    CARDS[n][0](s)
    return n, s.render(.6), s.id > 0


def board(ims, masks, brother, path):
    font = lambda n: ImageFont.truetype(os.path.join(HERE, "..", "fonts", "BarlowCondensed-Bold.ttf"), n)
    cw, g, top, text, strip = 1240, 24, 150, 130, 470
    ch = int(ims["side"].height * cw / ims["side"].width)
    out = Image.new("RGB", (2 * cw + 3 * g, top + 3 * (ch + text + g) + strip), (24, 26, 27))
    d = ImageDraw.Draw(out)
    d.text((g, 22), "HOPPER", font=font(104), fill=(255, 138, 79))
    for i, (n, (_, title, note)) in enumerate(CARDS.items()):
        x, y = g + i % 2 * (cw + g), top + i // 2 * (ch + text + g)
        out.paste(ims[n].resize((cw, ch), Image.LANCZOS), (x, y))
        d.text((x, y + ch + 10), title.upper(), font=font(58), fill=(255, 138, 79))
        d.text((x, y + ch + 76), note, font=font(36), fill=(222, 226, 224))
    base, px = out.height - 60, 125
    a = np.asarray(Image.open(brother).convert("RGBA").split()[3]) > 200
    ys, xs = np.where(a[:int(a.shape[0] * .985)])
    a = Image.fromarray((a[ys.min():ys.max(), xs.min():xs.max()] * 255).astype("uint8"))
    a = a.resize((int(a.width * 2.4 * px / a.height), int(2.4 * px)), Image.LANCZOS)
    x = 420
    out.paste((96, 190, 190), (x, base - a.height), a)
    d.text((x, base + 8), "BROTHER", font=font(34), fill=(96, 190, 190))
    x += a.width + 110
    for n, k, lab in (("side", 1, "GRUNT"), ("alpha", 1.4, "ALPHA")):
        m = masks[n]
        x0 = np.where(m.any(0))[0]
        m = m[:int(H * PPM) + 2, x0.min():x0.max()]
        im = Image.fromarray((m * 255).astype("uint8")).resize((int(m.shape[1] * px * k / PPM), int(m.shape[0] * px * k / PPM)), Image.LANCZOS)
        out.paste((222, 226, 224), (x, base - im.height), im)
        d.text((x + im.width // 2 - 40, base + 8), lab, font=font(34), fill=(222, 226, 224))
        x += im.width + 110
    out.save(path)


if __name__ == "__main__":
    out, brother = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    ims, masks = {}, {}
    with ProcessPoolExecutor(3) as ex:
        for n, im, m in ex.map(draw, CARDS):
            ims[n], masks[n] = im, m
            im.save(f"{out}/hopper_{n}.png")
    board(ims, masks, brother, f"{out}/hopper_board.png")
