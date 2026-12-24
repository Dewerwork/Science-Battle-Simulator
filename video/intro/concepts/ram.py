"""Development sketches for the chosen Battle Brother, the Ram.

    python ram.py outdir [card ...]      (needs numpy, scipy, pillow)

Side views are drawn facing left, then mirrored.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import hopper
from brothers import (BONE, DEEP, FAR, GUN, INK, STEEL, SUIT, TEAL, arm, bellows, belt, bolt, chainsword, fist, hose, leg, lens, limb,
                      piston, tasset, vents)
from grunts import HERE, blade
from paint import H, PPM, Sketch

A = np.array
WAIST = A((.05, 1.15))


class Fig:
    """Places one figure; its hull can lean about the waist."""

    def __init__(self, s, k=1.0, move=(0, 0), depth=0.0, haze=0.0, lean=0.0, shift=(0, 0)):
        self.s, self.k, self.m, self.d, self.hz, self.lean, self.sh = s, k, A(move, float), depth, haze, lean, A(shift, float)

    def base(self):
        self.s.place(self.k, 0, (0, 0), self.m, self.d, self.hz)

    def hull(self):
        self.s.place(self.k, self.lean, WAIST, self.k * (WAIST + self.sh) + self.m - WAIST, self.d, self.hz)

    def at(self, p):
        p = A(p, float) - WAIST
        c, d = np.cos(self.lean), np.sin(self.lean)
        return A((p[0] * c - p[1] * d, p[0] * d + p[1] * c)) + WAIST + self.sh


# ------------------------------------------------------------ side-on parts
def pack(s, serg):
    s.plate([(.26, 1.24), (.22, 1.86), (.40, 1.98), (.62, 1.88), (.68, 1.50), (.56, 1.26)], -.12, GUN, .07, .06)
    for k in range(7):
        y = 1.32 + k * .078
        s.plate([(.44, y), (.44, y + .040), (.73 - k * .012, y + .062), (.73 - k * .012, y + .022)], -.07, STEEL, .02, .012)
    for x, h in ((.36, .20), (.47, .14)):       # twin exhausts
        s.stroke([(x, 1.90), (x + .02, 1.95 + h * .5), (x + .09, 1.98 + h)], [.036, .034, .038], -.10, GUN, tex="rib", k=5, amt=.10, gloss=.7)
        s.stroke([(x + .085, 1.975 + h), (x + .10, 1.99 + h)], [.026, .024], -.06, INK)
    if serg:
        s.stroke([(.26, 1.86), (.30, 2.22), (.33, 2.58)], [.014, .012, .010], -.14, STEEL, gloss=.8)
        s.stroke([(.31, 2.55), (.56, 2.53)], [.010, .008], -.13, STEEL)
        s.shape([(.32, 2.55), (.54, 2.535), (.78, 2.47), (.98, 2.50), (.88, 2.40), (1.02, 2.30), (.80, 2.27), (.84, 2.16), (.56, 2.22), (.33, 2.19)],
                -.12, BONE, .04, tex="rays", k=22, amt=.35, soft=.06, gloss=.1)
        s.mark([(.40, 2.46), (.52, 2.36), (.40, 2.26)], .022, DEEP, .95)
        s.mark([(.52, 2.46), (.64, 2.36), (.52, 2.26)], .022, DEEP, .95)
    else:
        s.stroke([(.20, 2.0), (.24, 2.24), (.30, 2.46)], [.010, .007, .004], -.02, STEEL)


def hull(s, serg=False, n=3):
    """The wedge: brow, visor slot, grille jaw, flank hatch."""
    s.plate([(-.58, 1.40), (-.66, 1.66), (-.52, 1.92), (-.20, 2.08), (.16, 2.06), (.36, 1.88), (.36, 1.50), (.22, 1.26), (-.24, 1.20)], .05, TEAL, .10, .09)
    # brow in three overlapping plates
    s.plate([(.02, 1.85), (-.02, 2.055), (.15, 2.045), (.33, 1.88), (.24, 1.80)], .14, TEAL, .03, .022)
    s.plate([(-.27, 1.79), (-.31, 2.02), (-.18, 2.07), (.03, 2.06), (.07, 1.84)], .152, TEAL, .03, .022)
    brow = BONE if serg else TEAL
    s.plate([(-.61, 1.805), (-.535, 1.93), (-.29, 2.035), (-.22, 1.78), (-.42, 1.765)], .165, brow, .035, .026)
    s.plate([(-.52, 1.835), (-.475, 1.915), (-.33, 1.975), (-.30, 1.845), (-.42, 1.815)], .20, brow, .012, .010)
    s.mark([(-.24, 1.98), (.0, 2.00)], .0045)
    s.mark([(-.22, 1.90), (.0, 1.925)], .0045)
    # visor: hood, slot, slats
    s.plate([(-.655, 1.61), (-.60, 1.80), (-.30, 1.77), (-.04, 1.80), (-.02, 1.59), (-.30, 1.545)], .15, GUN, .04, .028)
    s.plate([(-.632, 1.65), (-.605, 1.745), (-.30, 1.705), (-.28, 1.605)], .185, INK, .004, .004, wear=0)
    if serg:            # one half of the visor is dead
        lens(s, [(-.61, 1.697), (-.54, 1.688), (-.475, 1.680)], [.018, .022, .017], .195)
        s.stroke([(-.45, 1.677), (-.31, 1.655)], [.016, .014], .195, (.10, .13, .14), gloss=1)
        for a, b in (((-.45, 1.70), (-.38, 1.655)), ((-.40, 1.69), (-.42, 1.65)), ((-.36, 1.68), (-.33, 1.64))):
            s.mark([a, b], .003, BONE, .8)
    else:
        lens(s, [(-.61, 1.697), (-.46, 1.678), (-.31, 1.655)], [.017, .022, .016], .195)
    for x in (-.555, -.465, -.375):
        s.stroke([(x, 1.735), (x + .012, 1.625)], [.0055, .0055], .222, GUN, gloss=.6)
    s.plate([(-.665, 1.755), (-.615, 1.815), (-.27, 1.785), (-.25, 1.745), (-.45, 1.745)], .215, GUN, .022, .014)
    for x, y in ((-.22, 1.73), (-.09, 1.745), (-.22, 1.61), (-.08, 1.635)):
        bolt(s, (x, y), .19, .011)
    vents(s, (-.145, 1.68), .10, .055, 3, .19, rot=.05)
    # grille jaw
    s.plate([(-.60, 1.42), (-.645, 1.585), (-.33, 1.515), (-.12, 1.545), (-.10, 1.30), (-.24, 1.22)], .15, TEAL, .035, .03)
    s.plate([(-.595, 1.455), (-.61, 1.54), (-.26, 1.465), (-.24, 1.275)], .18, INK, .006, .005, wear=0)
    for k in range(7):
        x = -.575 + k * .052
        s.stroke([(x, 1.542 - k * .0112), (x + .016, 1.448 - k * .023)], [.013, .013], .185, STEEL, gloss=.8)
    s.plate([(-.605, 1.405), (-.615, 1.455), (-.24, 1.285), (-.10, 1.33), (-.10, 1.285), (-.24, 1.215)], .20, GUN, .025, .016)
    s.stroke([(-.44, 1.335), (-.50, 1.30), (-.47, 1.255), (-.42, 1.28)], [.016, .016, .015, .012], .22, STEEL, gloss=1)   # tow hook
    # flank: panel seams, filler cap, grab rail, cables to the pack
    s.plate([(-.07, 1.30), (-.09, 1.55), (.02, 1.60), (.31, 1.58), (.32, 1.50), (.20, 1.29)], .14, DEEP, .025, .02)
    s.mark([(.06, 1.31), (.05, 1.58)], .0045)
    bolt(s, (-.02, 1.38), .17, .034, GUN)
    bolt(s, (-.02, 1.38), .20, .016, STEEL)
    hose(s, [(.12, 1.34), (.30, 1.24), (.46, 1.32)], .024, .16)
    hose(s, [(.17, 1.40), (.36, 1.31), (.48, 1.40)], .018, .15, col=(.16, .11, .07))
    for q in ((-.52, 1.865), (-.33, 1.955), (.10, 1.985), (.24, 1.87), (-.14, 1.28), (-.15, 1.50)):
        bolt(s, q, .215, .012)
    s.stroke([(-.20, 2.075), (-.19, 2.125), (.02, 2.13), (.04, 2.07)], [.011, .011, .011, .011], .12, STEEL)
    # lamp cluster
    s.plate([(-.36, 2.02), (-.38, 2.10), (-.24, 2.135), (-.20, 2.05)], .19, GUN, .03, .02)
    lens(s, [(-.372, 2.045), (-.378, 2.085)], [.017, .017], .22)
    if serg:            # claw scars, cut to bright metal
        for k in range(3):
            q = [(-.56 + k * .055, 1.90 + k * .025), (-.48 + k * .055, 1.77 + k * .01), (-.45 + k * .055, 1.58), (-.40 + k * .05, 1.44)]
            s.mark(q, .012, INK, .9, False)
            s.mark([A(p) + (.008, .002) for p in q], .005, STEEL, 1, False)


def shoulder(s, serg=False, n=3):
    s.plate([(-.16, 1.44), (-.22, 1.72), (-.08, 1.92), (.20, 1.94), (.38, 1.78), (.38, 1.52), (.20, 1.38)], .42, GUN, .05, .04)
    s.plate([(-.17, 1.62), (-.19, 1.735), (-.06, 1.90), (.19, 1.915), (.355, 1.77), (.355, 1.66), (.17, 1.60), (-.02, 1.58)], .455, BONE if serg else TEAL, .035, .028)
    s.plate([(-.15, 1.455), (-.175, 1.60), (-.02, 1.56), (.17, 1.58), (.36, 1.64), (.36, 1.53), (.19, 1.395)], .455, TEAL, .035, .028)
    s.plate([(-.115, 1.66), (-.125, 1.725), (-.03, 1.845), (.17, 1.86), (.295, 1.75), (.295, 1.69), (.16, 1.645), (-.01, 1.63)], .485, BONE if serg else TEAL, .012, .010)
    if serg:
        for o in (0, .085):
            s.mark([(-.02, 1.80 - o), (.09, 1.735 - o), (.20, 1.81 - o)], .017, DEEP, .95)
    else:
        for k in range(n):
            x = .09 + (k - (n - 1) / 2) * .062
            s.mark([(x, 1.68), (x, 1.82)], .015, BONE)
    vents(s, (.10, 1.49), .20, .09, 3, .485, rot=.10)
    for q in ((-.13, 1.61), (.31, 1.615), (-.12, 1.49), (.30, 1.54), (-.045, 1.875), (.20, 1.885)):
        bolt(s, q, .495, .012)
    # ram horn: ribbed steel over the leading edge
    s.plate([(-.21, 1.70), (-.36, 1.775), (-.33, 1.88), (-.09, 1.935), (-.06, 1.885)], .46, STEEL, .045, .035)
    for u in (.3, .55, .8):
        s.mark([(-.35 + u * .25, 1.80 - u * .07 + .0), (-.33 + u * .25, 1.88 + u * .05)], .006)


def gauntlet(s, ha, base, far=0.0, r=.085, col=DEEP):
    """The far hand: a knuckle ram, fingers closed behind it."""
    ha = A(ha, float)
    fist(s, ha, base, far, r)
    q = lambda x, y: ha + (x * r, y * r)
    s.plate([q(-1.2, 1.25), q(-1.75, 1.0), q(-1.8, -.95), q(-1.2, -1.3), q(-.75, -1.0), q(-.75, 1.0)], base + .05, col, .035, .025, far)
    for k in range(4):
        y = .85 - k * .56
        s.plate([q(-1.65, y + .22), q(-2.15, y + .12), q(-2.15, y - .12), q(-1.65, y - .22)], base + .07, STEEL, .03, .02, far)
    s.plate([q(.2, 1.3), q(-.5, 1.35), q(-.5, .9), q(.2, .85)], base + .06, GUN, .02, .014, far)


RUN = dict(lean=.0, shift=(0, 0), hipf=(.06, .98), hip=(.06, .98), kf=(.36, .56), af=(.84, .44), tf=(.92, .18),
           kn=(-.44, .74), an=(-.40, .20), to=(-.70, .16), fe=(-.66, 1.34), fh=(-1.02, 1.32), el=(.46, 1.38), ha=(.42, 1.02), ang=.24)
RUN2 = dict(RUN, lean=.10, kf=(-.40, .78), af=(-.30, .28), tf=(-.58, .20), kn=(.34, .52), an=(.80, .38), to=(.90, .13),
            fe=(-.60, 1.26), fh=(-.98, 1.42), el=(.50, 1.30), ha=(.36, .98), ang=.34)
SWING = dict(lean=.20, shift=(-.10, -.10), hipf=(.0, .90), hip=(.0, .90), kf=(.46, .56), af=(.98, .32), tf=(1.16, .12),
             kn=(-.56, .72), an=(-.62, .20), to=(-.94, .16), fe=(-.86, 1.10), fh=(-1.16, 1.26), el=(-.20, 1.98), ha=(-.10, 2.28), ang=.10)


def figure(s, pose, serg=False, n=3, **at):
    f = Fig(s, lean=pose["lean"], shift=pose["shift"], **at)
    f.base()
    leg(s, pose["hipf"], pose["kf"], pose["af"], pose["tf"], -.40, FAR, 1.16, DEEP)
    arm(s, f.at((-.30, 1.60)), pose["fe"], pose["fh"], -.36, FAR, 1.25, DEEP)
    gauntlet(s, pose["fh"], -.24, FAR)
    f.hull()
    pack(s, serg)
    f.base()
    top = f.at((.0, 1.30))
    bellows(s, [(.08, .98), (A((.08, .98)) + top) / 2, top], [.20, .19, .22], -.16, k=8)
    for x in (-.05, .12):
        piston(s, A((x, 1.05)), f.at((x - .02, 1.30)), .03, r=.022)
    f.hull()
    hull(s, serg, n)
    f.base()
    h = A(pose["hip"], float)
    leg(s, h, pose["kn"], pose["an"], pose["to"], .10, 0, 1.28, TEAL, BONE)
    s.place(f.k, 0, (0, 0), f.m + f.k * (h - (.06, .98)), f.d, f.hz)
    belt(s, .18, w=1.2)
    tasset(s, .10, 1.00, .30, .24, .24, rot=.15)
    f.base()
    L, w = (1.22, 1.75) if serg else (.88, 1.35)
    chainsword(s, pose["ha"], pose["ang"], L, .30, w)
    arm(s, f.at((.12, 1.60)), pose["el"], pose["ha"], .30, 0, 1.36)
    f.hull()
    shoulder(s, serg, n)
    s.place()


# ------------------------------------------------------------ the cards
def side(s):
    figure(s, RUN, move=(.10, -.03), k=1.04)


def swing(s):
    figure(s, SWING, move=(.0, -.03))


def sergeant(s):
    figure(s, RUN2, True, move=(-.04, -.05), k=1.06)


def squad(s):
    for x, k, dep, hz, n, p in ((.10, .50, -4.6, .50, 4, RUN), (1.62, .54, -4.0, .40, 2, RUN2), (-1.50, .60, -3.2, .28, 5, RUN), (.95, .70, -2.0, .14, 1, RUN)):
        figure(s, p, n=n, k=k, move=(x, (1 - k) * .75 - .12), depth=dep, haze=hz)
    figure(s, RUN2, True, k=.86, move=(-.52, -.02))


def visor(s):
    """Close-up on the hull. Everything drawn at size, with the small stuff added."""
    k = 3.3
    s.place(k, 0, (0, 0), (1.12, -4.10))
    pack(s, False)
    hull(s)
    # stencils, weld beads and cables that only read this close
    for i in range(4):
        x = -.225 + i * .030
        s.mark([(x, 1.325 + i * .003), (x + .003, 1.375 + i * .003)], .0055, BONE, .85, False)
    s.mark([(-.60, 1.60), (-.30, 1.535), (-.03, 1.575)], .0035, (.30, .20, .12), .8, False)
    hose(s, [(-.27, 2.07), (-.16, 2.02), (-.10, 1.93), (.06, 1.90)], .010, .21, k=40)
    for a, b in (((-.50, 1.90), (-.43, 1.85)), ((-.47, 1.91), (-.41, 1.865)), ((-.20, 1.96), (-.12, 1.88)), ((-.55, 1.50), (-.50, 1.44))):
        s.mark([a, b], .003, STEEL, .9, False)
    for u in np.linspace(0, 1, 7):
        bolt(s, (-.245 + .30 * u, 1.835 + .035 * u), .215, .006)
    shoulder(s)
    s.place()


def front_back(s):
    s.flip = False

    def both(f):
        for sg in (1, -1):
            f(lambda p: [(sg * x, y) for x, y in p], sg)

    def boots(m, back):
        s.plate(m([(.16, .0), (.16, .05), (.47, .05), (.47, .0)]), .20, SUIT, .02, .014, wear=.3)
        for k in range(4):
            s.plate(m([(.175 + k * .075, -.02), (.175 + k * .075, .02), (.225 + k * .075, .02), (.225 + k * .075, -.02)]), .20, SUIT, .012, .01, wear=.2)
        s.plate(m([(.17, .05), (.18, .15), (.24, .21), (.40, .21), (.45, .15), (.46, .05)]), .22, TEAL, .05, .04)
        if back:
            s.plate(m([(.24, .05), (.25, .16), (.38, .16), (.39, .05)]), .27, GUN, .02, .016)
        else:
            s.plate(m([(.18, .05), (.20, .115), (.43, .115), (.45, .05)]), .27, TEAL, .02, .018)
            s.mark(m([(.24, .16), (.40, .16)]), .005)

    def legs(back):
        def one(m, sg):
            bellows(s, m([(.16, 1.00), (.24, .60), (.31, .20)]), [.13, .115, .075], -.10)
            limb(s, *m([(.15, .98), (.255, .60)]), [(.12, .10, .10), (.35, .145, .145), (.75, .125, .125), (.90, .09, .09)], .02, TEAL, inner=(.28, .72, .64), seams=(.18, .82))
            limb(s, *m([(.255, .60), (.315, .16)]), [(.10, .10, .10), (.28, .145, .145), (.60, .135, .135), (.92, .10, .10)], .04, TEAL, inner=(.30, .74, .60), seams=(.20, .86), stripe=.93)
            c = m([(.255, .60)])[0]
            if back:
                bellows(s, m([(.235, .66), (.25, .60), (.262, .54)]), [.085, .085, .085], .10, k=4)
                piston(s, m([(.20, .70)])[0], m([(.23, .42)])[0], .16, r=.018)
                piston(s, m([(.30, .70)])[0], m([(.33, .42)])[0], .16, r=.018)
            else:
                s.plate([A(c) + q for q in ((-.10, .04), (-.06, .12), (.06, .12), (.10, .04), (.07, -.10), (-.07, -.10))], .12, BONE, .045, .035)
                bolt(s, c, .165, .028, GUN)
                bolt(s, c, .19, .013)
            boots(m, back)
            s.plate(m([(.10, 1.04), (.30, 1.03), (.36, .86), (.27, .80), (.13, .84)]), .14, TEAL, .03, .025)
            s.plate(m([(.11, .93), (.335, .925), (.37, .80), (.28, .74), (.14, .77)]), .125, TEAL, .03, .025)
            for q in ((.15, .995), (.27, .99)):
                bolt(s, m([q])[0], .165, .011)
        both(one)
        bellows(s, [(0, .98), (0, 1.12), (0, 1.30)], [.24, .24, .30], -.10, k=7)
        s.plate([(-.30, 1.02), (-.29, 1.12), (.29, 1.12), (.30, 1.02)], .15, GUN, .035, .025)
        for x in (-.24, -.13, .13, .24):
            s.plate([(x - .045, 1.00), (x - .045, 1.115), (x + .045, 1.115), (x + .045, 1.00)], .19, SUIT, .025, .015, wear=.4)
            s.mark([(x - .045, 1.08), (x + .045, 1.08)], .004)
        s.plate([(-.065, 1.01), (-.065, 1.13), (.065, 1.13), (.065, 1.01)], .19, STEEL, .025, .018)

    def arms(sword, back):
        def one(m, sg):
            sh, el, ha = m([(.60, 1.62), (.76, 1.32), (.76, 1.00)])
            if sg == sword:
                chainsword(s, ha, -1.32 if sg > 0 else -np.pi + 1.32, .62, .16, 1.15)
            arm(s, sh, el, ha, -.02, 0, 1.3)
            if sg != sword:
                r = .085
                s.plate([A(ha) + (x * r, y * r - .02) for x, y in ((-1.2, .9), (1.2, .9), (1.3, -.9), (.8, -1.5), (-.8, -1.5), (-1.3, -.9))], .16, DEEP, .035, .025)
                for k in range(4):
                    x = ha[0] + (-.95 + k * .63) * r
                    s.plate([(x - .02, ha[1] - .09), (x - .015, ha[1] - .185), (x + .015, ha[1] - .185), (x + .02, ha[1] - .09)], .18, STEEL, .025, .016)
        both(one)

    def pads(lead, back):
        def one(m, sg):
            s.plate(m([(.38, 1.46), (.36, 1.80), (.48, 1.95), (.72, 1.90), (.90, 1.70), (.90, 1.50), (.74, 1.40)]), .26, GUN, .05, .04)
            s.plate(m([(.39, 1.64), (.385, 1.79), (.49, 1.925), (.71, 1.88), (.875, 1.70), (.875, 1.62), (.62, 1.60)]), .30, TEAL, .035, .03)
            s.plate(m([(.40, 1.47), (.40, 1.61), (.62, 1.575), (.875, 1.60), (.875, 1.51), (.73, 1.42)]), .30, TEAL, .035, .03)
            s.mark(m([(.52, 1.62), (.55, 1.90)]), .005, last=False)
            for q in ((.43, 1.68), (.82, 1.67), (.44, 1.54), (.81, 1.55), (.50, 1.88)):
                bolt(s, m([q])[0], .345, .012)
            vents(s, m([(.63, 1.51)])[0], .16, .07, 3, .335)
            if sg == lead:
                for k in range(3):
                    s.mark(m([(.62 + k * .055, 1.68), (.62 + k * .055, 1.82 - k * .012)]), .013, BONE, .95, False)
            if not back:
                s.plate(m([(.36, 1.80), (.40, 1.93), (.60, 1.96), (.72, 1.90), (.58, 1.86)]), .345, STEEL, .04, .028)
        both(one)

    # ---- front. Its right hand, and so the sword, is on our left
    s.place(.93, move=(-1.12, .06))
    legs(False)
    arms(-1, False)
    s.plate([(-.30, 1.22), (-.44, 1.40), (-.50, 1.66), (-.42, 1.92), (-.24, 2.08), (.24, 2.08), (.42, 1.92), (.50, 1.66), (.44, 1.40), (.30, 1.22)], .06, TEAL, .11, .10)
    s.plate([(-.15, 1.84), (-.13, 2.07), (.13, 2.07), (.15, 1.84)], .17, TEAL, .035, .025)

    def face(m, sg):
        s.plate(m([(.165, 1.845), (.145, 2.065), (.24, 2.06), (.40, 1.91), (.44, 1.80)]), .165, TEAL, .035, .025)
        s.plate(m([(.20, 1.87), (.185, 2.00), (.24, 2.00), (.34, 1.90), (.36, 1.84)]), .20, TEAL, .012, .010)
        s.plate(m([(.30, 1.27), (.27, 1.57), (.46, 1.60), (.47, 1.52), (.42, 1.38)]), .16, TEAL, .035, .028)
        s.mark(m([(.29, 1.42), (.44, 1.46)]), .005)
        for q in ((.33, 1.33), (.32, 1.53), (.42, 1.55), (.38, 1.875), (.17, 2.02)):
            bolt(s, m([q])[0], .205, .012)
        s.stroke(m([(.17, 1.31), (.17, 1.255), (.12, 1.245), (.11, 1.275)]), [.015, .015, .014, .011], .24, STEEL, gloss=1)
    both(face)
    s.plate([(-.45, 1.60), (-.47, 1.78), (-.30, 1.83), (.30, 1.83), (.47, 1.78), (.45, 1.60), (.0, 1.555)], .17, GUN, .04, .028)
    s.plate([(-.36, 1.645), (-.38, 1.745), (.38, 1.745), (.36, 1.645), (.0, 1.61)], .205, INK, .004, .004, wear=0)
    for sg in (1, -1):
        lens(s, [(sg * .33, 1.698), (sg * .18, 1.690), (sg * .03, 1.680)], [.017, .022, .018], .215)
        for x in (.10, .19, .28):
            s.stroke([(sg * x, 1.745), (sg * x, 1.635)], [.0055, .0055], .245, GUN, gloss=.6)
    s.plate([(-.41, 1.755), (-.39, 1.81), (0, 1.85), (.39, 1.81), (.41, 1.755), (0, 1.77)], .235, GUN, .022, .015)
    s.stroke([(0, 1.77), (0, 1.60)], [.014, .014], .245, GUN, gloss=.6)
    s.plate([(-.27, 1.31), (-.29, 1.56), (0, 1.53), (.29, 1.56), (.27, 1.31), (.0, 1.27)], .17, INK, .006, .005, wear=0)
    for k in range(9):
        x = -.232 + k * .058
        s.stroke([(x * 1.03, 1.535 - .010 * (1 - abs(x) * 4)), (x, 1.32)], [.014, .014], .18, STEEL, gloss=.8)
    s.plate([(-.30, 1.24), (-.29, 1.325), (0, 1.295), (.29, 1.325), (.30, 1.24), (.0, 1.20)], .20, GUN, .025, .018)
    s.plate([(.17, 2.05), (.16, 2.14), (.31, 2.13), (.32, 2.04)], .18, GUN, .03, .02)
    for x in (.205, .275):
        s.stroke([(x, 2.09), (x + .001, 2.09)], [.024, .024], .20, (.7, .95, 1), glow=1)
    pads(-1, False)

    # ---- back
    s.place(.93, move=(1.02, .06))
    legs(True)
    arms(1, True)
    s.plate([(-.30, 1.22), (-.44, 1.40), (-.50, 1.66), (-.42, 1.92), (-.24, 2.08), (.24, 2.08), (.42, 1.92), (.50, 1.66), (.44, 1.40), (.30, 1.22)], .0, TEAL, .11, .10)
    s.stroke([(-.20, 1.95), (-.22, 2.20), (-.26, 2.46)], [.010, .007, .004], .05, STEEL)
    pads(1, True)
    s.plate([(-.30, 1.26), (-.34, 1.50), (-.33, 1.86), (-.22, 1.98), (.22, 1.98), (.33, 1.86), (.34, 1.50), (.30, 1.26)], .30, GUN, .07, .06)
    s.plate([(-.24, 1.30), (-.25, 1.82), (.25, 1.82), (.24, 1.30)], .36, INK, .006, .005, wear=0)
    for k in range(7):
        y = 1.325 + k * .071
        s.plate([(-.265, y), (-.265, y + .042), (.265, y + .042), (.265, y)], .37, STEEL, .025, .016)
    for x in (-.09, .09):
        s.plate([(x - .012, 1.29), (x - .012, 1.84), (x + .012, 1.84), (x + .012, 1.29)], .40, GUN, .015, .010)

    def stack(m, sg):
        s.stroke(m([(.15, 1.90), (.16, 2.05), (.20, 2.16)]), [.046, .044, .048], .34, GUN, tex="rib", k=5, amt=.10, gloss=.7)
        s.stroke(m([(.197, 2.15), (.202, 2.165)]), [.034, .032], .385, INK)
        hose(s, m([(.27, 1.36), (.38, 1.24), (.27, 1.14)]), .022, .34, k=12)
        for q in ((.285, 1.33), (.295, 1.84), (.19, 1.94)):
            bolt(s, m([q])[0], .375, .013)
    both(stack)
    s.place()


CARDS = {
    "side": (side, "The Brother", "Plates split into bolted panels. A ribbed horn leads the shoulder."),
    "front_back": (front_back, "Front and back", "Wider than a door. A radiator pack and twin exhausts behind."),
    "visor": (visor, "Visor", "No helmet: a barred slot cut into the hull, over a grille jaw."),
    "swing": (swing, "Swing", "Chain-sword overhead, hull tipped behind the blow."),
    "sergeant": (sergeant, "The Sergeant", "Bone brow, claw scars, half a dead visor and a longer blade."),
    "squad": (squad, "The squad", "Stripes on the shoulder tell them apart. The banner marks the Sergeant."),
}


def draw(n):
    if n.startswith("foe_"):
        return (n,) + hopper.draw(n[4:])[1:]
    s = Sketch(sum(map(ord, n)))
    s.flip, s.tint, s.halo = True, (.80, .97, 1), (.25, .62, .72)
    CARDS[n][0](s)
    return n, s.render(.6), s.id > 0


def board(ims, masks, path):
    font = lambda n: ImageFont.truetype(os.path.join(HERE, "..", "fonts", "BarlowCondensed-Bold.ttf"), n)
    teal, white, orange = (96, 205, 205), (222, 226, 224), (255, 138, 79)
    cw, g, top, text, strip = 1240, 24, 150, 130, 520
    ch = int(ims["side"].height * cw / ims["side"].width)
    out = Image.new("RGB", (2 * cw + 3 * g, top + 3 * (ch + text + g) + strip), (24, 26, 27))
    d = ImageDraw.Draw(out)
    d.text((g, 22), "RAM", font=font(104), fill=teal)
    for i, (n, (_, title, note)) in enumerate(CARDS.items()):
        x, y = g + i % 2 * (cw + g), top + i // 2 * (ch + text + g)
        out.paste(ims[n].resize((cw, ch), Image.LANCZOS), (x, y))
        d.text((x, y + ch + 10), title.upper(), font=font(58), fill=teal)
        d.text((x, y + ch + 76), note, font=font(36), fill=white)
    base, px, step = out.height - 60, 140, (out.width - 2 * g) / 4
    for i, (n, k, lab, c) in enumerate((("side", 1, "BROTHER", white), ("sergeant", 1, "SERGEANT", white), ("foe_side", 1, "HOPPER", orange), ("foe_alpha", 1.4, "ALPHA", orange))):
        m = masks[n]
        xs = np.where(m.any(0))[0]
        m = m[:int(H * PPM) + 2, xs.min():xs.max()]
        im = Image.fromarray((m * 255).astype("uint8")).resize((int(m.shape[1] * px * k / PPM), int(m.shape[0] * px * k / PPM)), Image.LANCZOS)
        out.paste(c, (int(g + (i + .5) * step - im.width / 2), base - im.height), im)
        d.text((g + (i + .5) * step, base + 8), lab, font=font(34), fill=c, anchor="ma")
    out.save(path)


if __name__ == "__main__":
    out, only = sys.argv[1], sys.argv[2:]
    os.makedirs(out, exist_ok=True)
    ims, masks = {}, {}
    with ProcessPoolExecutor(4) as ex:
        for n, im, m in ex.map(draw, only or [*CARDS, "foe_side", "foe_alpha"]):
            ims[n], masks[n] = im, m
            if n in CARDS:
                im.save(f"{out}/ram_{n}.png")
    if not only:
        board(ims, masks, f"{out}/ram_board.png")
