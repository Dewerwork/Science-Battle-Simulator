"""Six directions for the Battle Brothers, as concept sketches.

    python brothers.py outdir      (needs numpy, scipy, pillow)

Drawn facing left in metres, then mirrored: the Brothers run left to right.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import hopper
from grunts import HERE
from paint import H, PPM, Sketch

A = np.array
TEAL, DEEP, GUN, SUIT = (.085, .255, .268), (.050, .145, .158), (.135, .145, .155), (.070, .074, .080)
BONE, STEEL, BRASS, CLOTH = (.66, .63, .54), (.47, .49, .50), (.42, .29, .13), (.40, .37, .31)
INK = (.02, .025, .03)
FAR = .34


# ------------------------------------------------------------- kit of parts
def frame(a, b):
    a, b = A(a, float), A(b, float)
    d = b - a
    n = A([d[1], -d[0]]) / np.hypot(*d)
    if n[0] > 0 and abs(n[0]) > .35 or abs(n[0]) <= .35 and n[1] < 0:
        n = -n
    return a, d, n          # n points forward (or up, on a level limb)


def bolt(s, p, base, r=.011, col=STEEL, far=0.0):
    s.stroke([p, A(p, float) + (.0015, -.0015)], [r, r], base, col, far, gloss=.9)


def limb(s, a, b, prof, base, col=TEAL, far=0.0, t=.05, bevel=.045, inner=None, icol=None, seams=(), bolts=True, stripe=None):
    """Armour along a bone. prof: (along 0..1, reach forward, reach back)."""
    a, d, n = frame(a, b)
    at = lambda u, o: a + d * u + n * o
    s.plate([at(u, f) for u, f, _ in prof] + [at(u, -k) for u, _, k in reversed(prof)], base, col, t, bevel, far)
    U, F, K = zip(*prof)
    f, k = lambda u: np.interp(u, U, F), lambda u: np.interp(u, U, K)
    for u in seams:
        s.mark([at(u, f(u)), at(u, -k(u))], .0045)
    if stripe:
        s.mark([at(stripe, f(stripe)), at(stripe, -k(stripe))], .016, BONE, .9)
    if inner:
        u0, u1, g = inner
        um = (u0 + u1) / 2
        p = [at(u0, f(u0) * g), at(um, f(um) * g), at(u1, f(u1) * g), at(u1, -k(u1) * g), at(um, -k(um) * g), at(u0, -k(u0) * g)]
        s.plate([q + (q - np.mean(p, 0)) * .07 for q in p], base + t * .9, INK, .004, .004, far, 0)
        s.plate(p, base + t, icol or col, .018, .014, far)
        if bolts:
            for q in (p[0], p[2], p[3], p[5]):
                bolt(s, q + (np.mean(p, 0) - q) * .24, base + t + .018, .0085, far=far)


def bellows(s, pts, w, base, far=0.0, k=9, col=SUIT):
    s.stroke(pts, w, base, col, far, tex="seg", k=k, amt=.14, gloss=.25)


def hose(s, pts, r, base, far=0.0, k=22, col=SUIT):
    s.stroke(pts, [r, r, r], base, col, far, tex="rib", k=k, amt=.20, gloss=.4)


def piston(s, a, b, base, far=0.0, r=.02):
    a, b = A(a, float), A(b, float)
    s.stroke([a, a + (b - a) * .55], [r, r], base, GUN, far, gloss=.7)
    s.stroke([a + (b - a) * .5, b], [r * .55, r * .55], base + .004, STEEL, far, gloss=1)
    bolt(s, a, base + .02, r * .9, far=far)
    bolt(s, b, base + .02, r * .8, far=far)


def vents(s, p, w, h, n, base, far=0.0, rot=0.0):
    c, d = np.cos(rot), np.sin(rot)
    R = lambda x, y: A(p, float) + (x * c - y * d, x * d + y * c)
    s.plate([R(-w / 2, -h / 2), R(-w / 2, h / 2), R(w / 2, h / 2), R(w / 2, -h / 2)], base, GUN, .012, .010, far)
    for k in range(n):
        y = -h / 2 + h * (k + 1) / (n + 1)
        s.stroke([R(-w * .36, y), R(w * .36, y)], [h / n * .20] * 2, base + .008, STEEL, far, gloss=.9)


def lens(s, pts, w, base):
    s.stroke(pts, w, base, (.7, .95, 1), glow=1)


def boot(s, ank, toe, base, far=0.0, col=TEAL, h=.10):
    """Foot from ankle to toe tip, sole along the lower side."""
    ank, toe = A(ank, float), A(toe, float)
    u = (toe - ank) / np.hypot(*(toe - ank))
    n = A([-u[1], u[0]])
    if n[1] < 0:
        n = -n
    P = lambda x, y: ank + u * x + n * y
    L = np.hypot(*(toe - ank))
    s.plate([P(-.13, -.055), P(-.13, -.10), P(L, -.10), P(L + .02, -.06), P(L * .5, -.045)], base, SUIT, .02, .014, far, .3)
    for k in range(7):
        x = -.10 + k * (L + .08) / 6.5
        s.plate([P(x, -.095), P(x + .008, -.122), P(x + .035, -.122), P(x + .042, -.095)], base, SUIT, .012, .01, far, .2)
    s.plate([P(-.14, -.06), P(-.13, h * .55), P(-.05, h), P(.07, h * .95), P(L * .55, h * .30), P(L * .60, -.06)], base + .012, col, .035, .032, far)
    s.plate([P(L * .48, -.062), P(L * .50, h * .36), P(L * .78, h * .16), P(L + .012, -.03), P(L + .015, -.062)], base + .03, col, .03, .026, far)
    bolt(s, P(-.02, h * .30), base + .05, .018, far=far)
    s.mark([P(-.13, h * .10), P(-.02, h * .30), P(L * .52, h * .05)], .005, last=False, a=.6)


def leg(s, hip, knee, ank, toe, base, far=0.0, w=1.0, col=TEAL, knee_col=None, style=0):
    hip, knee, ank = (A(p, float) for p in (hip, knee, ank))
    bellows(s, [hip, (hip + knee) / 2, knee], [.115 * w, .10 * w, .075 * w], base - .06 * w, far)
    bellows(s, [knee, (knee * .4 + ank * .6), ank], [.075 * w, .075 * w, .060 * w], base - .02, far)
    piston(s, hip + (knee - hip) * .30 + frame(hip, knee)[2] * -.105 * w, knee + frame(hip, knee)[2] * -.06 * w, base + .03, far, .018)
    limb(s, hip, knee, [(.10, .10 * w, .09 * w), (.34, .135 * w, .10 * w), (.70, .115 * w, .075 * w), (.84, .080 * w, .05 * w)], base + .05, col, far,
         inner=(.28, .70, .62), seams=(.20, .77))
    limb(s, knee, ank, [(.10, .085 * w, .06 * w), (.26, .115 * w, .105 * w), (.55, .105 * w, .120 * w), (.86, .080 * w, .070 * w), (.94, .085 * w, .075 * w)], base + .06, col, far,
         inner=(.30, .74, .58), seams=(.20, .84), stripe=.90 if style == 0 else None)
    a, d, n = frame(knee, ank)
    u = d / np.hypot(*d)
    K = lambda x, y: knee + n * x + u * y
    s.plate([K(.13 * w, -.05), K(.10 * w, -.12), K(-.02, -.10), K(-.045 * w, 0), K(-.02, .09), K(.09 * w, .13), K(.135 * w, .06)], base + .10, knee_col or col, .04, .035, far)
    bolt(s, K(.02, 0), base + .14, .030 * w, GUN, far)
    bolt(s, K(.02, 0), base + .165, .014 * w, STEEL, far)
    boot(s, ank, toe, base + .04, far, col)


def fist(s, p, base, far=0.0, r=.058):
    p = A(p, float)
    s.plate([p + (-r, -r), p + (-r * 1.15, r * .4), p + (-r * .4, r * 1.1), p + (r * .9, r), p + (r * 1.1, -r * .5), p + (r * .3, -r * 1.15)], base, SUIT, .03, .025, far, .3)
    for k in range(4):
        s.stroke([p + (-r * .95, r * .6 - k * r * .46), p + (-r * .1, r * .72 - k * r * .46)], [r * .24, r * .22], base + .03, GUN, far, gloss=.5)


def arm(s, sh, el, ha, base, far=0.0, w=1.0, col=TEAL, icol=None):
    sh, el, ha = (A(p, float) for p in (sh, el, ha))
    bellows(s, [sh, (sh + el) / 2, el], [.085 * w, .080 * w, .066 * w], base - .06 * w, far)
    limb(s, sh, el, [(.38, .085 * w, .075 * w), (.60, .095 * w, .085 * w), (.86, .070 * w, .065 * w)], base + .04, col, far, inner=(.48, .78, .6), bolts=False)
    bellows(s, [el, ha], [.066 * w, .052 * w], base, far, 6)
    limb(s, el, ha, [(.08, .075 * w, .070 * w), (.24, .105 * w, .095 * w), (.60, .095 * w, .080 * w), (.80, .070 * w, .062 * w)], base + .08, col, far, inner=(.26, .64, .60), icol=icol, seams=(.72,))
    bolt(s, el, base + .13, .032 * w, GUN, far)
    bolt(s, el, base + .16, .014 * w, STEEL, far)
    fist(s, ha, base + .10, far)


def chainsword(s, hand, ang, L, base, w=1.0, body=TEAL):
    c, d = np.cos(ang), np.sin(ang)
    R = lambda x, y: A(hand, float) + (x * c - y * d, x * d + y * c)
    s.stroke([R(-.24, 0), R(.12, 0)], [.024, .024], base - .02, SUIT, tex="rib", k=10, amt=.18)
    s.plate([R(-.28, -.03), R(-.28, .03), R(-.22, .03), R(-.22, -.03)], base, STEEL, .02, .015)
    s.plate([R(.09, -.09 * w), R(.09, .08 * w), R(.17, .14 * w), R(.42, .14 * w), R(.50, .08 * w), R(.50, -.08 * w), R(.42, -.13 * w), R(.16, -.13 * w)], base + .02, body, .05, .035)
    s.mark([R(.40, .14 * w), R(.40, -.13 * w)], .005)
    vents(s, R(.265, 0), .17, .15 * w, 4, base + .07, rot=ang)
    for k in range(3):
        s.stroke([R(.20 + k * .05, .13 * w), R(.14 + k * .05, .19 * w), R(.05 + k * .05, .205 * w)], [.014, .014, .015], base + .01, STEEL, gloss=.9)
    n = int(L / .052)
    for k in range(n):
        x = .50 + k * (L - .08) / n
        h = (.066 - .016 * k / n) * w
        for g in (1, -1):
            s.plate([R(x, g * h), R(x + .034, g * h), R(x + .056, g * (h + .052)), R(x + .030, g * (h + .034))], base + .004, STEEL, .012, .008, wear=.2, gloss=.9)
    s.plate([R(.46, -.070 * w), R(.46, .070 * w), R(.48 + L * .94, .050 * w), R(.50 + L, 0), R(.48 + L * .94, -.050 * w)], base + .015, GUN, .022, .018)
    s.plate([R(.56, -.026 * w), R(.56, .026 * w), R(.44 + L * .9, .016 * w), R(.44 + L * .9, -.016 * w)], base + .036, BONE, .010, .008)
    for k in range(6):
        bolt(s, R(.62 + k * (L - .3) / 5, 0), base + .046, .010)


def pistol(s, hand, base, far=0.0):
    R = lambda x, y: A(hand, float) + (x, y)
    s.plate([R(-.40, .03), R(-.40, .10), R(-.10, .115), R(.06, .11), R(.07, .035), R(-.10, .02)], base, GUN, .035, .025, far)
    s.plate([R(-.26, .045), R(-.26, .09), R(-.03, .095), R(-.03, .045)], base + .035, DEEP, .012, .010, far)
    s.stroke([R(-.38, .066), R(-.52, .066)], [.026, .026], base, STEEL, far, gloss=1)
    s.plate([R(-.20, .03), R(-.18, -.09), R(-.11, -.09), R(-.10, .03)], base - .01, GUN, .025, .02, far)


def torso_core(s, w=1.0):
    bellows(s, [(.03, 1.02), (.0, 1.20), (-.06, 1.42)], [.17 * w, .155 * w, .18 * w], -.12, k=9)


def belt(s, base=.14, col=GUN, w=1.0):
    s.plate([(-.20 * w, 1.10), (-.19 * w, 1.19), (.21 * w, 1.15), (.22 * w, 1.05), (.0, 1.04)], base, col, .035, .025)
    s.plate([(-.17 * w, 1.10), (-.165 * w, 1.175), (-.07, 1.168), (-.07, 1.085)], base + .035, STEEL, .02, .015)
    for x in (.0, .10):
        s.plate([(x, 1.03), (x, 1.15), (x + .08, 1.145), (x + .08, 1.02)], base + .035, SUIT, .025, .015, wear=.4)
        s.mark([(x, 1.11), (x + .08, 1.105)], .004)


def tasset(s, x, y, w, h, base, col=TEAL, far=0.0, rot=0.0):
    c, d = np.cos(rot), np.sin(rot)
    R = lambda u, v: A((x, y), float) + (u * c - v * d, u * d + v * c)
    for k in range(2):
        v = -h * .42 * k
        s.plate([R(-w * .5, v), R(w * .5, v), R(w * (.56 + .05 * k), v - h * .5), R(w * .35, v - h * .60), R(-w * .45, v - h * .60), R(-w * (.60 + .05 * k), v - h * .48)], base - .012 * k, col, .025, .022, far)
    bolt(s, R(-w * .28, -h * .12), base + .025, far=far)
    bolt(s, R(w * .28, -h * .12), base + .025, far=far)


HIP, KN, AN, TO = (.02, 1.08), (-.44, .78), (-.40, .20), (-.66, .16)
HF, KF, AF, TF = (.0, 1.08), (.28, .60), (.80, .46), (.86, .20)
FSH, FEL, FHA = (-.18, 1.66), (-.46, 1.40), (-.86, 1.50)
SH, EL, HA = (.02, 1.66), (.36, 1.42), (.34, 1.06)


# ------------------------------------------------------------- the options
def diver(s):
    """Deep-sea salvage suit: a lamp-lit globe helmet, tanks, hoses, lead boots."""
    leg(s, HF, KF, AF, TF, -.40, FAR, 1.02, DEEP)
    arm(s, FSH, FEL, FHA, -.36, FAR, 1.0, DEEP)
    pistol(s, FHA, -.33, FAR)
    for y0, dx in ((1.24, .30), (1.20, .46)):      # tanks
        s.stroke([(dx, y0), (dx - .02, y0 + .28), (dx - .06, y0 + .58)], [.105, .108, .100], -.16 + dx * .1, TEAL, gloss=.7)
        for v in (.08, .30, .50):
            s.mark([(dx - .13, y0 + v), (dx + .10, y0 + v + .02)], .018, STEEL, .95, False)
        s.stroke([(dx - .06, y0 + .60), (dx - .07, y0 + .70), (dx - .16, y0 + .74)], [.030, .024, .024], -.1, BRASS, gloss=1)
        bolt(s, (dx - .07, y0 + .71), -.06, .035, BRASS)
    torso_core(s, 1.05)
    s.plate([(-.36, 1.36), (-.40, 1.58), (-.33, 1.74), (-.05, 1.80), (.18, 1.70), (.22, 1.44), (.12, 1.28), (-.22, 1.24)], .10, TEAL, .10, .09)
    s.plate([(-.37, 1.42), (-.38, 1.58), (-.20, 1.63), (-.08, 1.58), (-.08, 1.40), (-.20, 1.36)], .20, TEAL, .025, .02)
    for p in ((-.34, 1.46), (-.345, 1.56), (-.12, 1.56), (-.12, 1.43)):
        bolt(s, p, .225, .012, BRASS)
    s.stroke([(-.24, 1.50), (-.239, 1.499)], [.052, .052], .22, BRASS, gloss=1)
    s.stroke([(-.24, 1.50), (-.239, 1.499)], [.030, .030], .26, SUIT)
    s.stroke([(-.24, 1.50), (-.215, 1.52)], [.005, .004], .29, BONE)
    vents(s, (.06, 1.40), .15, .11, 3, .19, rot=-.2)
    hose(s, [(-.10, 1.35), (.10, 1.22), (.30, 1.24)], .032, .16)
    # brass collar and globe
    s.stroke([(-.42, 1.72), (-.22, 1.80), (.04, 1.76)], [.050, .062, .050], .16, BRASS, tex="rib", k=9, amt=.10, gloss=1)
    s.stroke([(-.22, 1.97), (-.225, 1.972)], [.215, .215], .10, TEAL, gloss=.9)
    s.mark([(-.17, 2.18), (-.10, 1.97), (-.15, 1.78)], .008)
    s.stroke([(-.355, 1.975), (-.358, 1.975)], [.112, .112], .26, BRASS, gloss=1)
    s.stroke([(-.375, 1.975), (-.378, 1.975)], [.080, .080], .32, (.7, .95, 1), glow=.95)
    for a in (-.06, 0, .06):
        s.stroke([(-.47, 1.975 + a), (-.28, 1.975 + a)], [.009, .009], .42, BRASS, gloss=1)
    for a in np.linspace(.4, 5.9, 8):
        bolt(s, (-.355 + .098 * np.cos(a), 1.975 + .098 * np.sin(a)), .37, .010, STEEL)
    s.stroke([(-.12, 1.99), (-.121, 1.989)], [.048, .048], .29, BRASS, gloss=1)
    s.stroke([(-.12, 1.99), (-.121, 1.989)], [.030, .030], .33, (.7, .95, 1), glow=.7)
    s.stroke([(-.34, 2.17), (-.22, 2.235), (-.06, 2.17)], [.018, .022, .018], .24, BRASS, gloss=1)
    s.plate([(-.40, 2.16), (-.42, 2.23), (-.34, 2.27), (-.30, 2.19)], .27, GUN, .03, .02)
    lens(s, [(-.425, 2.17), (-.415, 2.225)], [.016, .016], .30)
    hose(s, [(-.10, 2.13), (.16, 2.14), (.24, 1.92)], .030, .22)
    leg(s, HIP, KN, AN, TO, .10, 0, 1.10, TEAL, BRASS)
    belt(s, .22)
    tasset(s, .04, 1.05, .25, .24, .26, rot=.15)
    s.stroke([(.02, 1.70), (.06, 1.62), (.12, 1.54)], [.13, .155, .125], .26, TEAL, tex="seg", k=3, amt=.10, gloss=.7)
    for p in ((-.02, 1.70), (.12, 1.68), (.06, 1.60)):
        bolt(s, p, .43, .013, BRASS)
    chainsword(s, HA, .38, .95, .30)
    arm(s, SH, EL, HA, .30, 0, 1.08, TEAL, BRASS)


def bulwark(s):
    """A walking wall. Tower shield up front, everything else behind it."""
    leg(s, HF, KF, AF, TF, -.40, FAR, .98, DEEP)
    s.plate([(.20, 1.22), (.18, 1.72), (.36, 1.80), (.46, 1.70), (.48, 1.30), (.36, 1.18)], -.10, GUN, .06, .05)
    for k in range(5):
        s.plate([(.40, 1.30 + k * .085), (.40, 1.35 + k * .085), (.56, 1.37 + k * .085), (.56, 1.32 + k * .085)], -.06, STEEL, .02, .012)
    torso_core(s)
    s.plate([(-.36, 1.34), (-.38, 1.64), (-.26, 1.78), (.10, 1.80), (.24, 1.62), (.22, 1.36), (.08, 1.24), (-.24, 1.24)], .06, TEAL, .08, .07)
    s.plate([(-.20, 1.36), (-.22, 1.62), (.08, 1.64), (.14, 1.40)], .14, DEEP, .02, .015)
    vents(s, (-.02, 1.44), .20, .12, 4, .16)
    # low helm behind a gorget
    s.plate([(-.40, 1.80), (-.42, 1.98), (-.34, 2.11), (-.14, 2.14), (.0, 2.06), (.02, 1.84), (-.10, 1.76)], .08, TEAL, .06, .05)
    s.plate([(-.43, 1.94), (-.36, 2.13), (-.14, 2.17), (-.10, 2.08), (-.32, 2.02)], .15, BONE, .025, .02)
    s.plate([(-.44, 1.91), (-.43, 1.98), (-.16, 2.04), (-.14, 1.97)], .15, INK, .004, .004, wear=0)
    lens(s, [(-.425, 1.945), (-.30, 1.97), (-.18, 1.995)], [.013, .017, .010], .165)
    s.plate([(-.46, 1.66), (-.47, 1.86), (-.30, 1.90), (-.06, 1.88), (.08, 1.76), (-.10, 1.68)], .16, TEAL, .035, .03)
    for x in (-.40, -.26, -.10):
        bolt(s, (x, 1.76), .195, .012)
    leg(s, HIP, KN, AN, TO, .06, 0, 1.05)
    belt(s, .18)
    tasset(s, .06, 1.05, .26, .26, .22, rot=.18)
    # shield, seen three-quarter: thick edge then the face
    P = [(-.62, 2.16), (-1.04, 2.06), (-1.20, 1.86), (-1.24, .60), (-1.10, .34), (-.70, .28)]
    s.plate([(-.62, 2.16), (-.52, 2.10), (-.60, .32), (-.70, .28)], .30, GUN, .03, .025)
    s.plate(P, .32, TEAL, .05, .05)
    s.plate([(-.68, 2.04), (-1.00, 1.96), (-1.12, 1.80), (-1.15, 1.52), (-.69, 1.60)], .37, TEAL, .025, .02)
    s.plate([(-.695, 1.54), (-1.155, 1.46), (-1.165, 1.00), (-.72, .98)], .37, DEEP, .02, .018)
    s.plate([(-.725, .92), (-1.17, .94), (-1.17, .66), (-1.06, .46), (-.745, .40)], .37, TEAL, .025, .02)
    s.mark([(-.73, .84), (-1.17, .86)], .022, BONE, .9)
    s.plate([(-.74, 1.80), (-.74, 1.86), (-1.08, 1.80), (-1.09, 1.74)], .395, INK, .004, .004, wear=0)
    lens(s, [(-.78, 1.825), (-1.05, 1.775)], [.010, .010], .41)
    for k in range(5):
        x = -.76 - k * .085
        s.stroke([(x, 1.48 - k * .008), (x - .004, 1.05)], [.017, .017], .39, STEEL, gloss=.8)
    for x, y in ((-.71, 2.02), (-1.02, 1.93), (-.72, 1.63), (-1.12, 1.55), (-.75, .88), (-1.14, .90), (-.77, .45), (-1.05, .50), (-1.14, .70)):
        bolt(s, (x, y), .395, .015)
    for a, b in (((-.82, 1.36), (-1.10, 1.14)), ((-.90, 1.44), (-1.12, 1.27)), ((-.80, .72), (-.98, .58))):
        s.mark([a, b], .007, STEEL, .9, False)     # claw gouges
    s.plate([(-1.18, 1.36), (-1.36, 1.24), (-1.36, 1.18), (-1.18, 1.10)], .36, STEEL, .04, .03)
    bellows(s, [(-.12, 1.62), (-.36, 1.42), (-.56, 1.36)], [.08, .07, .055], .26)
    limb(s, (-.12, 1.62), (-.60, 1.34), [(.45, .08, .08), (.62, .10, .095), (.92, .07, .07)], .30, inner=(.54, .84, .6))
    # shoulder block with stripes, short breaching blade
    s.plate([(-.16, 1.50), (-.18, 1.76), (-.06, 1.88), (.18, 1.86), (.28, 1.72), (.26, 1.52), (.10, 1.44)], .46, TEAL, .06, .05)
    s.plate([(-.11, 1.55), (-.12, 1.74), (.02, 1.80), (.17, 1.78), (.21, 1.68), (.20, 1.55)], .52, TEAL, .02, .016)
    s.mark([(-.02, 1.56), (-.02, 1.76)], .016, BONE)
    s.mark([(.05, 1.56), (.05, 1.78)], .016, BONE)
    chainsword(s, HA, .30, .62, .30, 1.15)
    arm(s, SH, EL, HA, .30, 0, 1.0)


def knight(s):
    """Tall and lean. Narrow slit helm, long tabard, a two-handed sword."""
    leg(s, (.0, 1.16), (.30, .66), (.82, .50), (.90, .24), -.40, FAR, .80, DEEP, style=1)
    # trailing cloth
    s.shape([(.04, 1.80), (.36, 1.76), (.78, 1.66), (1.20, 1.72), (1.62, 1.58), (1.42, 1.46), (1.66, 1.30), (1.30, 1.24), (1.44, 1.02), (1.02, 1.06), (1.06, .84), (.70, 1.00), (.34, 1.10), (.16, 1.30)],
            -.30, DEEP, .09, tex="rays", k=34, amt=.45, soft=.14, gloss=.15)
    bellows(s, [(.02, 1.12), (-.02, 1.30), (-.08, 1.50)], [.125, .110, .14], .0, k=10)
    for k in range(4):         # lobster-tail waist
        y = 1.18 + k * .060
        s.plate([(-.17 - k * .010, y), (-.18 - k * .012, y + .07), (.10 - k * .004, y + .055), (.13 - k * .004, y - .02)], .05 + k * .008, TEAL if k % 2 else GUN, .03, .02)
    s.plate([(-.30, 1.46), (-.37, 1.62), (-.30, 1.78), (-.14, 1.86), (.06, 1.82), (.13, 1.66), (.08, 1.46), (-.10, 1.40)], .10, TEAL, .09, .08)
    s.plate([(-.335, 1.62), (-.28, 1.75), (-.13, 1.80), (-.12, 1.52), (-.27, 1.50)], .19, TEAL, .02, .018)
    s.mark([(-.20, 1.50), (-.22, 1.78)], .012, BONE)
    s.plate([(-.36, 1.80), (-.33, 1.92), (-.10, 1.95), (.04, 1.88), (.02, 1.78), (-.16, 1.76)], .16, GUN, .03, .025)
    # helm: tall, keeled, one vertical and one level slit
    s.plate([(-.37, 1.90), (-.44, 2.02), (-.41, 2.20), (-.28, 2.36), (-.12, 2.36), (-.04, 2.22), (-.04, 1.98), (-.12, 1.88)], .12, TEAL, .07, .06)
    s.plate([(-.38, 1.90), (-.455, 2.02), (-.425, 2.21), (-.33, 2.31), (-.25, 2.18), (-.24, 1.96), (-.28, 1.89)], .18, STEEL, .035, .03)
    s.plate([(-.45, 2.095), (-.445, 2.145), (-.21, 2.175), (-.20, 2.12)], .215, INK, .004, .004, wear=0)
    lens(s, [(-.435, 2.12), (-.33, 2.135), (-.225, 2.148)], [.008, .014, .010], .23)
    for k in range(4):
        s.mark([(-.40 + k * .032, 1.95 + .004 * k), (-.415 + k * .032, 2.04 + .004 * k)], .0065, INK, .95, False)
    s.shape([(-.30, 2.34), (-.20, 2.46), (.04, 2.52), (.36, 2.42), (.60, 2.46), (.46, 2.34), (.56, 2.22), (.26, 2.26), (-.02, 2.28), (-.12, 2.30)], .06, BONE, .05, tex="rays", k=40, amt=.4, soft=.06, gloss=.2)
    leg(s, (.02, 1.16), (-.46, .84), (-.40, .22), (-.68, .17), .08, 0, .84, TEAL, STEEL, style=1)
    # tabard over the lead thigh
    s.shape([(-.16, 1.20), (.10, 1.17), (.16, 1.00), (.30, .80), (.34, .56), (.22, .64), (.14, .52), (.04, .66), (-.08, .60), (-.12, .84), (-.20, 1.02)], .22, CLOTH, .05, tex="rays", k=20, amt=.35, soft=.06, gloss=.1)
    s.mark([(-.10, 1.12), (.02, .90), (.10, .66)], .022, TEAL, .9)
    s.plate([(-.20, 1.15), (-.20, 1.225), (.13, 1.20), (.14, 1.12)], .29, GUN, .025, .02)
    bolt(s, (-.13, 1.185), .32, .024, BONE)
    # sword over the shoulder in both hands
    R = lambda x, y: A((.26, 1.30)) + (x * np.cos(.62) - y * np.sin(.62), x * np.sin(.62) + y * np.cos(.62))
    s.stroke([R(-.34, 0), R(.14, 0)], [.022, .022], .24, SUIT, tex="rib", k=16, amt=.2)
    bolt(s, R(-.36, 0), .26, .034, BONE)
    s.plate([R(.13, -.17), R(.13, .17), R(.18, .19), R(.20, .04), R(.20, -.04), R(.18, -.19)], .26, STEEL, .03, .02)
    s.plate([R(.19, -.055), R(.19, .055), R(1.36, .040), R(1.52, 0), R(1.36, -.040)], .25, STEEL, .025, .045, wear=.4, gloss=1)
    s.plate([R(.24, -.012), R(.24, .012), R(1.05, .008), R(1.05, -.008)], .275, GUN, .004, .004, wear=.2)
    arm(s, (-.20, 1.68), (-.30, 1.36), (.02, 1.15), .18, .12, .80, DEEP)
    s.plate([(-.14, 1.60), (-.17, 1.76), (-.06, 1.90), (.13, 1.88), (.22, 1.74), (.20, 1.58), (.08, 1.54)], .33, TEAL, .06, .05)
    for k in range(3):
        s.plate([(-.12 + k * .02, 1.58 - k * .06), (-.13 + k * .02, 1.64 - k * .06), (.21 + k * .015, 1.62 - k * .06), (.20 + k * .015, 1.55 - k * .06)], .32 - k * .01, TEAL if k % 2 else GUN, .03, .02)
    s.mark([(-.13, 1.76), (.05, 1.80), (.20, 1.74)], .010, BONE, .9, False)
    arm(s, (.04, 1.70), (.38, 1.52), (.28, 1.32), .30, 0, .82, TEAL, STEEL)


def rigger(s):
    """A person strapped into a loading frame. Open cage, bare pistons, hazard paint."""
    def frame_leg(hip, knee, ank, toe, base, far, col):
        hip, knee, ank = (A(p, float) for p in (hip, knee, ank))
        s.stroke([hip + (-.02, -.02), (hip + knee) / 2 + (-.01, .0), knee], [.090, .080, .058], base, CLOTH, far, tex="fib", k=4, amt=.12, gloss=.05)
        s.stroke([knee, (knee + ank) / 2, ank], [.058, .056, .046], base, CLOTH, far, tex="fib", k=4, amt=.12, gloss=.05)
        n1, n2 = frame(hip, knee)[2], frame(knee, ank)[2]
        for (a, b, n) in ((hip, knee, n1), (knee, ank, n2)):
            d = b - a
            for o in (.085, -.085):
                s.stroke([a + n * o * .5, a + d * .5 + n * o, b + n * o * .6], [.026, .024, .026], base + .07, col, far, gloss=.7)
            piston(s, a + d * .12 - n * .13, a + d * .86 - n * .11, base + .08, far, .026)
            for u in (.35, .66):
                s.plate([a + d * u + n * .10, a + d * (u + .09) + n * .10, a + d * (u + .09) - n * .10, a + d * u - n * .10], base + .085, GUN, .016, .012, far)
        for p, r in ((hip, .105), (knee, .080), (ank, .060)):
            s.stroke([p, p + (.001, .001)], [r, r], base + .06, col, far, gloss=.7)
            bolt(s, p, base + .13, r * .62, GUN, far)
            bolt(s, p, base + .16, r * .28, STEEL, far)
        boot(s, ank + (0, -.02), toe, base + .05, far, col, .07)
    frame_leg(HF, KF, AF, TF, -.42, FAR, DEEP)

    def big_arm(sh, el, ha, base, far, col):
        sh, el, ha = (A(p, float) for p in (sh, el, ha))
        for a, b, w in ((sh, el, .050), (el, ha, .058)):
            n = frame(a, b)[2]
            for o in (1, -1):
                s.stroke([a + n * w * o, b + n * w * .8 * o], [.030, .028], base, col, far, gloss=.7)
            for u in (.25, .5, .75):
                s.stroke([a + (b - a) * u + n * w, a + (b - a) * (u + .12) - n * w], [.014, .014], base - .01, GUN, far)
            piston(s, a + (b - a) * .10 - n * w * 2, a + (b - a) * .85 - n * w * 1.7, base + .03, far, .026)
        for p, r in ((sh, .115), (el, .088)):
            s.stroke([p, p + (.001, .001)], [r, r], base + .02, col, far, gloss=.7)
            bolt(s, p, base + .10, r * .6, GUN, far)
            bolt(s, p, base + .14, r * .28, STEEL, far)
    big_arm((-.16, 1.80), (-.62, 1.60), (-1.02, 1.36), -.36, FAR, DEEP)
    for a in (.30, -.35, -.95):       # grabbing claw
        v, u = A([-np.cos(a), np.sin(a)]), A([np.sin(a), np.cos(a)])
        s.stroke([A((-1.04, 1.35)), A((-1.04, 1.35)) + v * .18 + u * .05, A((-1.04, 1.35)) + v * .34 - u * .03], [.036, .034, .004], -.30, STEEL, FAR, gloss=.9)
    # engine and stacks
    s.plate([(.14, 1.20), (.12, 1.78), (.24, 1.86), (.56, 1.82), (.62, 1.70), (.60, 1.28), (.48, 1.18)], -.14, TEAL, .08, .06)
    vents(s, (.40, 1.56), .26, .34, 7, -.055)
    s.mark([(.16, 1.26), (.60, 1.30)], .024, BONE, .9, False)
    for x, h in ((.30, .34), (.42, .26)):
        s.stroke([(x, 1.80), (x + .02, 1.84 + h * .7), (x + .10, 1.86 + h)], [.034, .034, .038], -.12, STEEL, tex="rib", k=6, amt=.08, gloss=.9)
    # the pilot
    s.stroke([(.02, 1.06), (-.02, 1.30), (-.10, 1.58)], [.13, .135, .155], .0, CLOTH, tex="fib", k=4, amt=.12, gloss=.05)
    s.plate([(-.26, 1.36), (-.29, 1.60), (-.18, 1.69), (.02, 1.68), (.05, 1.42), (-.08, 1.32)], .13, DEEP, .035, .03)
    for y in (1.40, 1.54):
        s.stroke([(-.27, y), (-.10, y - .02), (.06, y + .01)], [.018, .018, .018], .17, SUIT)
    s.stroke([(-.14, 1.70), (-.20, 1.80)], [.06, .055], .05, SUIT)
    s.stroke([(-.215, 1.92), (-.225, 1.93)], [.128, .128], .08, TEAL, gloss=.8)
    s.plate([(-.345, 1.90), (-.33, 1.975), (-.18, 1.99), (-.17, 1.91)], .20, INK, .004, .004, wear=0)
    lens(s, [(-.33, 1.935), (-.25, 1.945), (-.19, 1.945)], [.016, .022, .012], .21)
    s.plate([(-.36, 1.79), (-.355, 1.87), (-.20, 1.88), (-.19, 1.80), (-.27, 1.76)], .19, GUN, .025, .02)
    hose(s, [(-.24, 1.80), (-.14, 1.70), (.04, 1.74)], .020, .2)
    # roll cage
    for pts in ([(-.40, 1.34), (-.50, 1.70), (-.44, 2.04), (-.22, 2.16), (.10, 2.10), (.22, 1.80)], [(-.40, 1.34), (-.18, 1.22), (.12, 1.20)], [(-.48, 1.74), (-.20, 1.76), (.18, 1.80)]):
        s.stroke(pts, [.028] * 3, .24, TEAL, gloss=.8)
    for p in ((-.49, 1.72), (-.40, 1.35), (.18, 1.80), (-.24, 2.155), (.10, 2.10)):
        s.stroke([p, A(p) + (.001, .001)], [.040, .040], .25, GUN, gloss=.6)
        bolt(s, p, .29, .014)
    s.plate([(-.52, 2.06), (-.53, 2.14), (-.40, 2.19), (-.38, 2.10)], .25, GUN, .03, .02)
    lens(s, [(-.52, 2.075), (-.52, 2.125)], [.020, .020], .28)
    frame_leg(HIP, KN, AN, TO, .10, 0, TEAL)
    belt(s, .16)
    big_arm((.06, 1.78), (.50, 1.50), (.42, 1.06), .30, 0, TEAL)
    for u in range(4):
        s.mark([(.13 + u * .085, 1.79 - u * .055), (.19 + u * .085, 1.70 - u * .055)], .012, BONE, .9, False)
    chainsword(s, (.42, 1.02), .34, 1.02, .34, 1.25)
    fist(s, (.42, 1.04), .44, 0, .075)


def ram(s):
    """No neck, no helmet: the visor is cut into the hull. A small tank that runs."""
    leg(s, (.06, .98), (.36, .56), (.84, .44), (.92, .18), -.40, FAR, 1.12, DEEP)
    arm(s, (-.30, 1.62), (-.66, 1.34), (-1.02, 1.30), -.36, FAR, 1.25, DEEP)
    s.plate([(-1.20, 1.20), (-1.22, 1.42), (-1.02, 1.48), (-.92, 1.38), (-.92, 1.20), (-1.06, 1.12)], -.26, DEEP, .05, .04, FAR)
    s.plate([(.26, 1.24), (.22, 1.86), (.40, 1.98), (.62, 1.88), (.68, 1.50), (.56, 1.26)], -.12, GUN, .07, .06)
    for k in range(6):
        s.plate([(.44, 1.34 + k * .085), (.44, 1.385 + k * .085), (.72 - k * .012, 1.41 + k * .085), (.72 - k * .012, 1.365 + k * .085)], -.07, STEEL, .02, .012)
    bellows(s, [(.08, .98), (.04, 1.14), (.0, 1.30)], [.20, .19, .22], -.16, k=8)
    # hull: a wedge, all planes
    s.plate([(-.58, 1.40), (-.66, 1.66), (-.52, 1.92), (-.20, 2.08), (.16, 2.06), (.36, 1.88), (.36, 1.50), (.22, 1.26), (-.24, 1.20)], .05, TEAL, .10, .09)
    s.plate([(-.55, 1.86), (-.21, 2.05), (.15, 2.03), (.30, 1.88), (.02, 1.84), (-.30, 1.78)], .15, TEAL, .035, .03)
    s.plate([(-.64, 1.62), (-.58, 1.80), (-.30, 1.75), (-.06, 1.78), (-.06, 1.60), (-.30, 1.55)], .15, GUN, .03, .025)
    s.plate([(-.622, 1.655), (-.60, 1.735), (-.33, 1.695), (-.33, 1.61)], .18, INK, .004, .004, wear=0)
    lens(s, [(-.60, 1.692), (-.48, 1.674), (-.35, 1.654)], [.016, .022, .016], .19)
    s.plate([(-.60, 1.42), (-.645, 1.59), (-.33, 1.51), (-.12, 1.54), (-.10, 1.30), (-.24, 1.22)], .15, TEAL, .035, .03)
    for k in range(5):
        s.stroke([(-.55 + k * .075, 1.50 - k * .012), (-.52 + k * .075, 1.36 - k * .016)], [.014, .014], .185, SUIT)
    for p in ((-.52, 1.85), (-.24, 1.99), (.10, 1.98), (-.10, 1.74), (-.10, 1.64), (-.15, 1.30), (-.15, 1.50)):
        bolt(s, p, .19, .014)
    s.mark([(-.46, 1.93), (-.36, 1.80)], .018, BONE, .9, False)
    s.plate([(-.12, 2.06), (-.13, 2.14), (.06, 2.16), (.10, 2.06)], .10, GUN, .03, .02)
    lens(s, [(-.12, 2.10), (-.115, 2.12)], [.022, .022], .13)
    s.stroke([(.20, 2.0), (.24, 2.24), (.30, 2.48)], [.010, .007, .004], .0, STEEL)
    leg(s, (.06, .98), (-.44, .74), (-.40, .20), (-.70, .16), .10, 0, 1.24, TEAL, BONE)
    belt(s, .18, w=1.2)
    tasset(s, .10, 1.00, .30, .24, .24, rot=.15)
    # shoulder ram, layered
    s.plate([(-.16, 1.44), (-.22, 1.72), (-.08, 1.92), (.20, 1.94), (.38, 1.78), (.38, 1.52), (.20, 1.38)], .42, TEAL, .07, .06)
    s.plate([(-.10, 1.50), (-.14, 1.70), (-.04, 1.84), (.18, 1.86), (.30, 1.74), (.30, 1.54), (.17, 1.46)], .49, TEAL, .022, .018)
    for k in range(3):
        s.mark([(-.01 + k * .075, 1.50), (-.01 + k * .075, 1.82)], .014, BONE)
    for p in ((-.09, 1.69), (.24, 1.72), (.24, 1.55), (-.06, 1.53)):
        bolt(s, p, .52, .012)
    s.plate([(-.22, 1.72), (-.36, 1.80), (-.30, 1.88), (-.08, 1.92)], .41, STEEL, .04, .03)
    chainsword(s, (.42, 1.02), .24, .88, .30, 1.35)
    arm(s, (.12, 1.60), (.46, 1.38), (.42, 1.02), .30, 0, 1.32)


def ranger(s):
    """Veteran on foot: plates over canvas, long coat, respirator, one big shoulder."""
    w = .84
    leg(s, HF, KF, AF, TF, -.40, FAR, w, DEEP, style=1)
    arm(s, FSH, FEL, FHA, -.36, FAR, .80, DEEP)
    pistol(s, FHA, -.33, FAR)
    # coat tails
    s.shape([(-.14, 1.24), (.16, 1.24), (.46, 1.16), (.84, 1.18), (1.22, 1.02), (1.10, .88), (1.24, .72), (.88, .74), (.86, .54), (.56, .70), (.42, .58), (.26, .80), (.08, .94)],
            -.24, DEEP, .09, tex="rays", k=30, amt=.42, soft=.13, gloss=.12)
    # pack roll and pouches
    s.stroke([(.16, 1.74), (.34, 1.72)], [.085, .085], -.12, CLOTH, tex="rib", k=3, amt=.05, gloss=.05)
    s.plate([(.12, 1.26), (.10, 1.62), (.36, 1.64), (.42, 1.54), (.40, 1.28)], -.10, GUN, .06, .05)
    s.plate([(.18, 1.32), (.18, 1.48), (.36, 1.48), (.36, 1.32)], -.03, SUIT, .03, .02, wear=.4)
    s.mark([(.18, 1.43), (.36, 1.43)], .005)
    s.stroke([(.30, 1.60), (.34, 1.92), (.42, 2.28)], [.008, .006, .003], -.1, STEEL)
    s.stroke([(.04, 1.08), (-.02, 1.30), (-.12, 1.62)], [.145, .140, .170], .0, CLOTH, tex="fib", k=4, amt=.10, gloss=.05)
    s.plate([(-.30, 1.42), (-.34, 1.60), (-.27, 1.74), (-.08, 1.76), (.06, 1.66), (.06, 1.44), (-.10, 1.36)], .14, TEAL, .06, .05)
    s.plate([(-.29, 1.46), (-.31, 1.60), (-.20, 1.66), (-.14, 1.62), (-.14, 1.44)], .20, TEAL, .018, .014)
    for k in range(3):
        s.plate([(-.25 + k * .012, 1.37 - k * .065), (-.255 + k * .012, 1.42 - k * .065), (.05 + k * .02, 1.42 - k * .065), (.06 + k * .02, 1.36 - k * .065)], .13 - k * .008, TEAL if k % 2 else DEEP, .025, .018)
    s.stroke([(-.24, 1.74), (-.10, 1.50), (.10, 1.24)], [.022, .022, .022], .22, (.16, .11, .07), gloss=.2)
    for u in (.35, .55, .75):
        p = A((-.24, 1.74)) + (A((.10, 1.24)) - A((-.24, 1.74))) * u
        s.plate([p + (-.045, -.02), p + (-.02, .05), p + (.045, .025), p + (.02, -.045)], .24, SUIT, .025, .016, wear=.4)
    # scarf, hood, mask
    s.shape([(-.36, 1.76), (-.30, 1.87), (-.08, 1.88), (.08, 1.80), (.34, 1.84), (.62, 1.76), (.40, 1.72), (.52, 1.62), (.20, 1.68), (-.10, 1.70)], .20, BONE, .05, tex="rays", k=26, amt=.4, soft=.06, gloss=.1)
    s.shape([(-.40, 2.06), (-.32, 2.20), (-.16, 2.25), (.02, 2.16), (.10, 1.98), (.05, 1.82), (-.12, 1.78), (-.20, 1.90), (-.24, 2.02)], .14, DEEP, .09, tex="rays", k=22, amt=.18, soft=.10, gloss=.12)
    s.plate([(-.39, 1.86), (-.41, 2.04), (-.35, 2.12), (-.20, 2.10), (-.16, 1.94), (-.22, 1.84)], .15, GUN, .05, .04)
    s.plate([(-.415, 1.985), (-.405, 2.055), (-.23, 2.055), (-.22, 1.99)], .21, INK, .004, .004, wear=0)
    lens(s, [(-.40, 2.018), (-.32, 2.024), (-.245, 2.022)], [.014, .019, .010], .22)
    s.stroke([(-.40, 1.90), (-.455, 1.885)], [.050, .046], .20, GUN, gloss=.6)
    bolt(s, (-.462, 1.883), .24, .030, STEEL)
    s.stroke([(-.26, 1.90), (-.261, 1.899)], [.044, .044], .21, TEAL, gloss=.7)
    vents(s, (-.26, 1.90), .05, .05, 3, .245)
    hose(s, [(-.24, 1.86), (-.16, 1.72), (.02, 1.60)], .019, .27)
    leg(s, HIP, KN, AN, TO, .08, 0, .88, TEAL, BONE, style=1)
    belt(s, .20)
    s.shape([(-.12, 1.10), (.18, 1.08), (.30, .92), (.36, .70), (.22, .76), (.12, .66), (.02, .82), (-.10, .92)], .24, DEEP, .05, tex="rays", k=16, amt=.35, soft=.06, gloss=.12)
    # one big shoulder, tally marks on it
    s.plate([(-.16, 1.52), (-.20, 1.72), (-.08, 1.86), (.14, 1.86), (.26, 1.72), (.24, 1.52), (.08, 1.45)], .46, TEAL, .06, .05)
    s.plate([(-.14, 1.46), (-.13, 1.53), (.23, 1.52), (.22, 1.44)], .45, GUN, .03, .02)
    s.plate([(-.12, 1.39), (-.12, 1.46), (.22, 1.45), (.20, 1.37)], .44, TEAL, .03, .02)
    for k in range(4):
        s.mark([(-.07 + k * .045, 1.62), (-.06 + k * .045, 1.76)], .008, BONE, .9, False)
    s.mark([(-.10, 1.65), (.10, 1.74)], .008, BONE, .9, False)
    chainsword(s, HA, .40, .84, .30, .92)
    arm(s, SH, EL, HA, .30, 0, .86, TEAL, BONE)


ALL = {
    "diver": (diver, "Diver", "Deep-sea salvage suit. Lamp-lit globe helmet, tanks and brass."),
    "bulwark": (bulwark, "Bulwark", "A walking wall. Five shields side by side make a line."),
    "knight": (knight, "Knight", "Tall and lean, with a slit helm, torn cloth and a greatsword."),
    "rigger": (rigger, "Rigger", "A person strapped into a loading frame. Open cage, bare pistons."),
    "ram": (ram, "Ram", "No neck, no helmet. The visor is cut straight into the hull."),
    "ranger": (ranger, "Ranger", "Veteran on foot: plates over canvas, long coat, respirator."),
}


def draw(n):
    if n == "hopper":
        return hopper.draw("side")
    s = Sketch(sum(map(ord, n)))
    s.flip, s.tint, s.halo = True, (.80, .97, 1), (.25, .62, .72)
    s.place(1.06, move=(.12, -.05))
    ALL[n][0](s)
    return n, s.render(.6), s.id > 0


def board(ims, masks, path):
    font = lambda n: ImageFont.truetype(os.path.join(HERE, "..", "fonts", "BarlowCondensed-Bold.ttf"), n)
    cw, g, top, text, strip = 1240, 24, 44, 130, 400
    ch = int(ims["ram"].height * cw / ims["ram"].width)
    out = Image.new("RGB", (2 * cw + 3 * g, top + 3 * (ch + text + g) + strip), (24, 26, 27))
    d = ImageDraw.Draw(out)
    for i, (n, (_, title, note)) in enumerate(ALL.items()):
        x, y = g + i % 2 * (cw + g), top + i // 2 * (ch + text + g)
        out.paste(ims[n].resize((cw, ch), Image.LANCZOS), (x, y))
        d.text((x, y + ch + 10), f"{i + 1}  {title.upper()}", font=font(58), fill=(96, 205, 205))
        d.text((x, y + ch + 76), note, font=font(36), fill=(222, 226, 224))
    base, px = out.height - 60, 108
    step = (out.width - 2 * g) / 7
    for i, n in enumerate([*ALL, "side"]):
        m, foe = masks[n], n == "side"
        xs = np.where(m.any(0))[0]
        m = m[:int(H * PPM) + 2, xs.min():xs.max()]
        k = px / PPM / (1 if foe else 1.06)
        im = Image.fromarray((m * 255).astype("uint8")).resize((int(m.shape[1] * k), int(m.shape[0] * k)), Image.LANCZOS)
        x = int(g + i * step + (step - im.width) / 2)
        c = (255, 138, 79) if foe else (222, 226, 224)
        out.paste(c, (x, base - im.height), im)
        lab = "HOPPER" if foe else ALL[n][1].upper()
        d.text((g + (i + .5) * step, base + 8), lab, font=font(34), fill=c, anchor="ma")
    out.save(path)


if __name__ == "__main__":
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    ims, masks = {}, {}
    with ProcessPoolExecutor(4) as ex:
        for n, im, m in ex.map(draw, [*ALL, "hopper"]):
            ims[n], masks[n] = im, m
            if n != "side":
                im.save(f"{out}/brother_{n}.png")
    board(ims, masks, f"{out}/brother_options.png")
