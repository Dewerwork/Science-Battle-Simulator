"""The Hopper: Assault Grunt, modelled from concepts/hopper.py.

build(M, alpha=False) returns {part name: object}. Rest pose is the concept
board's standing pose, facing +X, so joint angles are offsets from that.
"""
import math

import bpy
from mathutils import Vector

from forge import V, Y, Z, Part, at, lerp, sk

NECK, TAIL = (-.27, 1.06), (.12, .975)
HIP, KNEE, ANKLE, TOE = sk((.16, 1.0), .12), sk((.66, 1.86), .40), sk((.74, .50), .56), sk((.60, .035), .52)
MID = [sk((-.02, .98), .10), sk((-.10, .72), .24), sk((.04, .48), .30), sk((-.06, .24), .28), sk((-.12, .005), .31)]
SHO, ELB, WRI = sk((-.18, 1.02), .11), sk((-.33, .79), .26), sk((-.54, .69), .30)


def side(v, s):
    return V(v.x, v.y * s, v.z)


def section(p, path, rad, a, b, n, mat, sides, shape=lambda q: 1, early=0.0, **k):
    """The stretch a..b of a longer tube, so jointed pieces line up as one. n counts samples on
    the whole tube; shape(q) is its surface relief; early starts it inside the piece in front."""
    m = round(n * (b - a + early))
    q = [lerp(a - early, b, i / m) for i in range(m + 1)]
    pts = [at(path, x) for x in q]
    step = sum((v - u).length for u, v in zip(pts, pts[1:])) / (m + .5)
    p.tube(pts, [at(rad, x) * shape(x) * (.96 if x < a - 1e-6 else 1) for x in q], mat, sides, step, smooth=False, **k)


def thorax(p, alpha):
    p.body([((.24, 1.05), (.22, .90), .070), ((.10, 1.12), (.08, .90), .105), ((-.04, 1.18), (-.04, .92), .130), ((-.18, 1.17), (-.16, .95), .118), ((-.32, 1.12), (-.30, .98), .062)],
           "hide", ribs=(18, .035))
    for s in (1, -1):
        for k in range(4):      # gill cuts, ember behind them
            x = -.09 + k * .060
            pts = [p.find(x + dx, z, s) for dx, z in ((.004, 1.045 - k * .008), (-.006, 1.00 - k * .008), (.004, .955 - k * .008))]
            if all(q for q, _ in pts):
                p.tube([q - n * .002 for q, n in pts], [.002, .0085, .002], "glow", 8, .006)
                p.tube([q + n * .003 + V(.014, 0, 0) for q, n in pts], [.002, .009, .002], "shell", 8, .006)
        # hood: three swept blades a side, each over the next
        p.leaf([sk((-.12, 1.08), s * .115), sk((.10, 1.08), s * .185), sk((.42, 1.045), s * .27), sk((.84, 1.02), s * .33)],
               [.055, .092, .060, .001], [(0, s * 1, .45), (0, s, .8)], "shell", .014, .30, (7, .13))
        p.leaf([sk((-.25, 1.12), s * .075), sk((-.02, 1.18), s * .165), sk((.30, 1.18), s * .27), sk((.66, 1.19), s * .36)],
               [.050, .108, .072, .001], [(0, s * .8, .7), (0, s * .6, 1)], "shell", .014, .30, (7, .13))
        p.leaf([sk((-.36, 1.13), s * .030), sk((-.16, 1.25), s * .095), sk((.08, 1.315), s * .185), sk((.33, 1.40), s * .30)],
               [.040, .092, .060, .001], [(0, s * .45, 1), (0, s * .3, 1)], "shell", .014, .30, (7, .13))
        for k in range(3):      # wrinkles of hide where the arm goes in
            p.tube([sk((-.10 - k * .035, 1.03), s * .118), sk((-.17 - k * .03, .985 + k * .012), s * .135), sk((-.24 - k * .022, 1.02), s * .100)], [.004, .013, .004], "hide", 8)
    p.leaf([sk((-.37, 1.12)), sk((-.18, 1.275)), sk((.04, 1.335)), sk((.30, 1.345))], [.030, .068, .050, .001], (0, 0, 1), "shell", .014, .30, (5, .14))
    for k in range(0 if alpha else 3):
        quill(p, k, (.15, .19, .16)[k], .021, "ash")
    # neck
    p.tube([sk((-.22, 1.065)), sk((-.32, 1.065)), sk((-.41, 1.07))], [.078, .060, .056], "hide", 24, rings=(5, .06))


def quill_root(k):
    return -.10 + k * .115, 1.285 + .028 * min(k, 2)


def quill(p, k, L, r, mat):
    x, z = quill_root(k)
    p.tube([sk((x, z)), sk((x + L * .32, z + L * .58)), sk((x + L * .98, z + L * .98))], [r, .015, .001], mat, 12, .006, (.7, 1), rings=(max(6, int(L * 40)), .06))


def horn(p, k):
    """A quill that moves: its root runs on into the shell."""
    quill(p, k, (.42, .62, .56, .44, .32)[k], .028, "claw")
    root = sk(quill_root(k))
    p.rod(root - Z * .04, root + V(-.004, 0, .008), .022, "claw", 12, .026)


ABDOMEN = [sk(q) for q in ((.08, .98), (.34, .92), (.62, .74), (.86, .50), (.99, .27))]
CUTS = 0, .345, .67, 1          # the joints lie under the third and sixth slate


def abdomen(p, j):
    """Section j of three, each with its own slates; needles on the last."""
    path, rad = ABDOMEN, [.082, .104, .098, .062, .006]
    laps = lambda q: 1 + .13 * (min(q * 9 % 1 * 5, 1) * (1 - q * 9 % 1 * .75) - .4)
    section(p, path, rad, CUTS[j], CUTS[j + 1], 100, "hide", 36, laps, .03 if j else 0, squash=(1.05, 1))
    N = 8
    for k in ((0, 1, 2), (3, 4, 5), (6, 7))[j]:
        q = .05 + k / N * .86
        c, d = at(path, q), at(path, q + .115)
        r, r1 = at(rad, q), at(rad, min(1, q + .115))
        up = V(0, 0, 1) if k < 3 else V(-.6, 0, 1)
        p.saddle(c, d, up, r * 1.00 + .006, r1 * 1.0 + .006, 1.75, "shell", (9, .035), .45, .010, (0, .024))
        # ember in the gap below each slate's trailing corner
        t = (d - c).normalized()
        u = (up - t * up.dot(t)).normalized()
        for s in (1, -1):
            w = t.cross(u) * s
            m = c + t * (d - c).length * .78
            ring = lambda g, h: m + (u * math.cos(g) + w * math.sin(g)) * (r1 + h) + t * (.030 * (g - 1.6))
            p.tube([ring(g, .010) for g in (1.25, 1.75, 2.25, 2.75)], [.001, .0085 * r1 / .09 + .002, .0070 * r1 / .09 + .002, .001], "glow", 10, .006)
    if j < 2:
        return
    end = at(path, .93)
    for y, a in ((0, 0), (.035, .06), (-.035, .06)):   # three needles
        p.spike([end + V(0, y * .4, 0), end + V(-.055, y * 1.6, -.10 + a * .3), end + V(-.13 - a * .5, y * 3.2, -.21 + a)], .015, "claw", 10)


def mask(p, alpha):
    """Head shell, eyes, cheeks, feeler roots."""
    S = [((-.37, 1.13), (-.38, 1.01), .046), ((-.45, 1.185), (-.47, .975), .088), ((-.56, 1.15), (-.585, .925), .098), ((-.68, 1.01), (-.675, .815), .072), ((-.775, .84), (-.755, .685), .040), ((-.845, .60), (-.835, .585), .003)]
    p.body(S, "shell", 48, 60, .16, (19, .040), 2.1)
    lead = p.last
    for s in (1, -1):
        for k, (x, z, r) in enumerate(((-.525, 1.080, .024), (-.592, 1.020, .0195), (-.650, .945, .0155), (-.698, .862, .0115))):
            q, n = p.find(x, z, s)
            if not q:
                continue
            f = V(.62, 0, -.78)
            f = (f - n * f.dot(n)).normalized()
            g = n.cross(f)
            loop = [q + n * .004 + (f * math.cos(a) * 1.35 + g * math.sin(a)) * r * 1.18 for a in (i * math.tau / 12 for i in range(13))]
            p.tube(loop, [r * .30] * 13, "shell", 8, .004)
            ring = lambda h, w: [q + n * h + (f * math.cos(a) * 1.3 + g * math.sin(a)) * r * w for a in (i * math.tau / 16 for i in range(16))]
            p.shell([ring(-.012, 1.0), ring(.002, .98), ring(.35 * r, .72), ring(.52 * r, .25)], "glow", 0)
            up = g if g.z > 0 else -g      # heavy lid
            p.tube([q + n * .006 + f * r * 1.7 + up * r * .55, q + n * r * .55 + up * r * 1.15, q + n * .008 - f * r * 1.7 + up * r * .75], [.002, r * .42, .003], "shell", 8, .004)
        p.last = lead
        # cheek and brow plates break up the big side of the mask
        p.leaf([sk((-.385, 1.10), s * .055), sk((-.455, 1.150), s * .078), sk((-.55, 1.150), s * .066), sk((-.66, 1.045), s * .036)], [.012, .034, .026, .001], (0, s * .8, .75), "shell", .010, .25, (4, .16))
        c = [p.find(x, z, s) for x, z in ((-.42, 1.04), (-.50, .995), (-.60, .925), (-.70, .800))]
        if all(q for q, _ in c):
            p.leaf([q + n * .004 for q, n in c], [.018, .032, .024, .001], [n for _, n in c], "shell", .010, .25, (5, .16))
        for a, b, w in (((-.47, 1.10), (-.505, 1.045), .004), ((-.70, .79), (-.755, .69), .0045), ((-.45, .995), (-.52, .955), .0035)):
            i, j = p.find(*a, s), p.find(*b, s)
            if i[0] and j[0]:
                p.tube([i[0] + i[1] * .006, (i[0] + j[0]) / 2 + i[1] * .008, j[0] + j[1] * .006], [.001, w, .001], "glow", 6, .006)
        for k in range(5):      # mouth strands
            t = k / 4
            a = V(.47 + .20 * t, s * (.045 - .02 * t), .965 - .17 * t)
            L = (.085, .115, .095, .110, .07)[k]
            p.tube([a, a + V(-.008, s * .004, -L * .5), a + V(-.030, 0, -L)], [.0075, .006, .001], "hide", 8, .006, rings=(6, .10))
        p.tube([sk((-.455, 1.165), s * .045), sk((-.475, 1.20), s * .052)], [.026, .021], "hide", 14, .008, rings=(2, .06))


def feeler(p, s, cut, j):
    """Section j of a feeler: three on a whole one, two on the Alpha's bitten one."""
    pts = [sk((-.47, 1.18), s * .05), sk((-.60, 1.50), s * .13), sk((-.36, 1.86), s * .26), sk((.12, 1.98), s * .42), sk((.62, 1.90), s * .55)]
    if cut:
        pts, rad, k, ends = pts[:3], [.0175, .0145, .013], 22, (0, .5, 1)
        for a in j * ((-.05, .02, .05), (.01, -.02, .07), (.05, .02, .02)):
            p.spike([pts[-1], pts[-1] + Vector(a) * .5, pts[-1] + Vector(a)], .009, "claw", 6)
    else:
        rad, k, ends = [.0175, .0140, .0115, .0085, .0025], 60, (0, .25, .5, 1)
    section(p, pts, rad, ends[j], ends[j + 1], k * 6, "ash", 10, lambda q: 1 + .09 * math.cos(q * k * math.tau), .008 if j else 0)


def jaw(p, s):
    pts = [sk((-.42, 1.00), s * .062), sk((-.52, .90), s * .098), sk((-.65, .74), s * .078), sk((-.735, .60), s * .034), sk((-.725, .525), s * .010)]
    rad = [.032, .031, .026, .015, .001]
    p.tube(pts, rad, "shell", 18, .008, (.72, 1.1), flutes=(5, .12), rings=(16, .035))
    p.leaf([pts[0] + V(.02, s * .022, .012), at(pts, .28) + V(.012, s * .026, .006), at(pts, .55) + V(.012, s * .020, .004), at(pts, .84) + V(.006, s * .008, .004)], [.014, .030, .022, .001], (.35, s, .15), "shell", .009, .55, (5, .16))
    p.tube([pts[0] + V(-.02, 0, .01), pts[0] + V(.015, 0, -.012)], [.036, .036], "hide", 16, .008, rings=(2, .05))
    for k in range(7):
        q = .22 + k * .105
        c, r = at(pts, q), at(rad, q)
        L = (.030, .046, .034, .052, .036, .046, .026)[k]
        d = V(.55, -s * .75, .42).normalized()
        p.spike([c + d * r * .4, c + d * (r * .7 + L * .6), c + d * (r * .7 + L * .85) + V(.012, 0, -.016)], .0085, "claw", 7, step=.006)


def uarm(p, s):
    a, b = side(SHO, s), side(ELB, s)
    p.tube([a + V(-.03, 0, .02), lerp(a, b, .45) + V(-.012, s * .012, 0), b], [.066, .056, .040], "hide", 32, flutes=(7, .08))
    p.leaf([a + V(.01, s * .045, .06), lerp(a, b, .4) + V(-.015, s * .060, .025), b + V(.0, s * .035, .0)], [.028, .044, .010], (-.25, s, .25), "shell", .010, .5, (5, .12))


def farm(p, s, alpha):
    a, b = side(ELB, s), side(WRI, s)
    p.tube([a, lerp(a, b, .4) + V(0, 0, -.010), b], [.043, .044, .028], "hide", 32, flutes=(7, .09))
    p.leaf([a + V(-.03, s * .02, .030), lerp(a, b, .5) + V(0, s * .030, .038), b + V(.03, s * .01, .025)], [.018, .038, .008], (-.1, s * .75, .8), "shell", .010, .6, (5, .12))
    p.spike([a + V(-.02, 0, .0), a + V(-.075, s * .015, -.02), a + V(-.13, s * .02, .01)], .015, "claw")


def claw(p, s, alpha):
    w = .070 if alpha else .054
    pts = [side(v, s) for v in (sk((-.54, .68), .30), sk((-.78, .84), .43), sk((-1.12, .78), .50), sk((-1.40, .48), .46), sk((-1.48, .20), .38))]
    n, m = 150, 14              # sickle: thick spine, thin inner edge
    ws = [.55 * w, w, .86 * w, .52 * w, .002]
    verts = []
    prof = [(1.0, 0), (.84, .28), (.55, .38), (.34, .24), (.12, .34), (-.30, .22), (-.78, .06), (-1.0, 0),
            (-.78, -.06), (-.30, -.22), (.12, -.34), (.34, -.24), (.55, -.38), (.84, -.28)]
    m = len(prof)
    for i in range(n + 1):
        q = i / n
        c, r = at(pts, q), max(at(ws, q), .001)
        t = (at(pts, min(1, q + .01)) - at(pts, max(0, q - .01))).normalized()
        o = V(0, -s * .10, 1)
        o = V(-t.z, 0, t.x) if abs(t.z) + abs(t.x) > .01 else o
        o = (o - t * o.dot(t)).normalized()
        o = o if o.z > 0 or q > .5 else -o
        z = t.cross(o)
        rip = 1 + (.075 * math.sin(q * 95) + .04 * math.sin(q * 41 + 1)) * (1 - q)
        verts += [c + o * r * a * (rip if a > .3 else 1) + z * r * b * rip for a, b in prof]
    f = [(j * m + k, j * m + (k + 1) % m, (j + 1) * m + (k + 1) % m, (j + 1) * m + k) for j in range(n) for k in range(m)]
    p.mesh(verts, f + [list(range(m)), list(range(n * m, (n + 1) * m))], "claw")
    # dark sheath gripping the root
    p.tube([lerp(pts[0], pts[1], -.08), at(pts, .06), at(pts, .15)], [w * .62, w * .80, w * .70], "hide", 16, .008, (.62, 1), rings=(4, .05))
    p.leaf([at(pts, .02) + Z * w * .7, at(pts, .20) + Z * w * 1.02, at(pts, .36) + V(.004, 0, w * .98), at(pts, .52) + V(.02, 0, w * .66)], [.016, .030, .020, .001], (0, 0, 1), "shell", .010, .8, (5, .14))
    if alpha:
        for k in range(11):
            q = .34 + k * .055
            c, r = at(pts, q), at(ws, q)
            t = (at(pts, q + .01) - at(pts, q - .01)).normalized()
            o = V(t.z, 0, -t.x).normalized()
            p.spike([c + o * r * .7, c + o * (r + .030) - t * .008, c + o * (r + .046) - t * .030], .012, "claw", 7, step=.006)


def thigh(p, s, alpha):
    a, b = side(HIP, s), side(KNEE, s)
    d = b - a
    n = V(.86, 0, .50)
    n = (n - d.normalized() * n.dot(d.normalized())).normalized()
    out = V(0, s, 0)
    p.tube([a - d * .02, lerp(a, b, .26) + n * .010, lerp(a, b, .62) + n * .008, b], [.094, .116, .064, .032], "hide", 32, .014, (.78, 1), flutes=(9, .085))
    for y, k in ((.55, 0), (-.55, 1)):      # long muscle cords
        p.tube([lerp(a, b, .05) + out * y * .13, lerp(a, b, .35) + out * y * .155 - n * .02, lerp(a, b, .85) + out * y * .055], [.010, .026, .006], "hide", 12, flutes=(5, .10))
    p.leaf([lerp(a, b, .04) + n * .062, lerp(a, b, .32) + n * .125, lerp(a, b, .68) + n * .085, b + n * .050 + d * .06, b + d * .16 + n * .055], [.030, .082, .060, .034, .001], n, "shell", .016, .62, (7, .12), 48)
    p.leaf([lerp(a, b, .10) + out * .080 + n * .03, lerp(a, b, .34) + out * .098 + n * .035, lerp(a, b, .66) + out * .062 + n * .03], [.018, .050, .002], (n.x * .4, s, n.z * .4), "shell", .012, .4, (5, .14))
    for k in range(4 if alpha else 3):
        c = lerp(a, b, .40 + k * .145) + n * (.118 - k * .012)
        L = .17 if alpha else .105
        p.spike([c, c + n * L * .5 + d.normalized() * L * .45, c + n * L * .6 + d.normalized() * L * 1.15], .016, "claw", 10)


def shin(p, s, alpha):
    a, b = side(KNEE, s), side(ANKLE, s)
    d = b - a
    t = d.normalized()
    m = V(1, 0, 0)
    m = (m - t * m.dot(t)).normalized()
    w = t.cross(m)
    p.tube([a, lerp(a, b, .28) + m * .012, lerp(a, b, .65) + m * .006, b], [.036, .042, .027, .021], "hide", 24, .008, flutes=(6, .15), rings=(15, .045))
    p.leaf([a - t * .03 - m * .022, lerp(a, b, .25) - m * .034, lerp(a, b, .55) - m * .022, lerp(a, b, .86) - m * .016], [.014, .032, .022, .001], -m, "shell", .012, .7, (5, .12), 44)
    p.tube([a - t * .035, a + t * .035], [.043, .041], "hide", 16, .008, rings=(2, .06))
    c = 9 if alpha else 8
    for k in range(c):
        q = .15 + k * .69 / (c - 1)
        L = (.125 if alpha else .088) * (1 - .25 * abs(k / (c - 1) - .4))
        for g in (1, -1):
            o = (m * .75 + w * g * .62).normalized()
            v = lerp(a, b, q + (.02 if g > 0 else 0)) + m * .010
            p.spike([v + o * .018, v + o * (.02 + L * .55) + t * .008, v + o * (.02 + L * .92) - t * L * .38], .0125, "claw", 8, step=.010)


def foot(p, s):
    a, b = side(ANKLE, s), side(TOE, s)
    p.tube([a, lerp(a, b, .4) + V(-.03, 0, 0), b], [.024, .026, .022], "hide", 14, .010, rings=(8, .08))
    p.tube([b + V(0, 0, .022), b + V(0, 0, -.008)], [.026, .024], "hide", 12, .008)
    for x, y, L in ((1, 0, .20), (.72, .70, .17), (.72, -.70, .17), (-1, 0, .11)):
        v = V(x, y, 0)
        p.spike([b, b + v * L * .5 + Z * .022, b + v * L + V(0, 0, -.033)], .0175, "claw", 10)


def fleg(p, s):
    P = [side(v, s) for v in MID]
    p.tube([P[0] + V(0, -s * .02, .03), lerp(P[0], P[1], .5) + V(.014, s * .01, 0), P[1]], [.050, .043, .032], "hide", 28, flutes=(6, .09))
    p.leaf([lerp(P[0], P[1], .1) + V(.03, s * .030, 0), lerp(P[0], P[1], .5) + V(.025, s * .045, .01), P[1] + V(.01, s * .022, -.02)], [.014, .032, .002], (.4, s, .3), "shell", .010, .5, (5, .12))


def fshin(p, s):
    P = [side(v, s) for v in MID]
    p.tube(P[1:], [.033, .027, .019, .003], "hide", 14, .012, flutes=(5, .08))
    p.leaf([P[1] + V(.024, s * .012, .02), lerp(P[1], P[2], .5) + V(.028, s * .012, 0), P[2] + V(.018, s * .008, 0), lerp(P[2], P[3], .6) + V(.018, 0, 0)], [.010, .022, .018, .001], (1, s * .4, .2), "shell", .009, .7, (5, .12))
    for k in range(3):
        c = at(P[1:], .40 + k * .13)
        p.spike([c, c + V(-.028, s * .010, .004), c + V(-.048, s * .012, .026)], .008, "claw", 6, step=.008)


def build(M, alpha=False, name="Grunt", share=None):
    root = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(root)
    if alpha:
        root.scale = (1.4,) * 3
    out, org = {"root": root}, {"root": Vector()}

    def add(key, par, origin, fn):
        if share:
            ob = share[key].copy()
            ob.name, ob.parent = f"{name}.{key}", out[par]
            bpy.context.scene.collection.objects.link(ob)
            out[key], org[key] = ob, Vector(origin)
            return
        p = Part(M, origin)
        fn(p)
        out[key], org[key] = p.finish(f"{name}.{key}", out[par], org[par]), Vector(origin)

    add("body", "root", (0, 0, 1.0), lambda p: thorax(p, alpha))
    for j, key in enumerate(("tail", "tail2", "tail3")):
        add(key, ("body", "tail", "tail2")[j], at(ABDOMEN, CUTS[j]) if j else sk(TAIL), lambda p: abdomen(p, j))
    for k in range(5 if alpha else 0):
        add(f"quill{k}", "body", sk(quill_root(k)) - Z * .03, lambda p: horn(p, k))
    add("head", "body", sk(NECK), lambda p: mask(p, alpha))
    for k, s in (("L", 1), ("R", -1)):
        cut = alpha and s > 0
        for j, o in enumerate((sk((-.47, 1.18), s * .05), sk((-.60, 1.50), s * .13), sk((-.36, 1.86), s * .26))[:2 if cut else 3]):
            add(("feeler", "feeler2", "feeler3")[j] + k, ("head", "feeler" + k, "feeler2" + k)[j], o, lambda p: feeler(p, s, cut, j))
        add("jaw" + k, "head", sk((-.42, 1.0), s * .062), lambda p: jaw(p, s))
        add("uarm" + k, "body", side(SHO, s), lambda p: uarm(p, s))
        add("farm" + k, "uarm" + k, side(ELB, s), lambda p: farm(p, s, alpha))
        add("claw" + k, "farm" + k, side(WRI, s), lambda p: claw(p, s, alpha))
        add("thigh" + k, "body", side(HIP, s), lambda p: thigh(p, s, alpha))
        add("shin" + k, "thigh" + k, side(KNEE, s), lambda p: shin(p, s, alpha))
        add("foot" + k, "shin" + k, side(ANKLE, s), lambda p: foot(p, s))
        add("fleg" + k, "body", side(MID[0], s), lambda p: fleg(p, s))
        add("fshin" + k, "fleg" + k, side(MID[1], s), lambda p: fshin(p, s))
    return out


def pose_stand():
    """Small breaks in symmetry so it reads as alive."""
    return {"thighL": -.05, "shinL": .10, "footL": -.05, "uarmL": -.10, "farmL": -.06, "clawL": .05, "feelerL": .06, "head": .03,
            "flegL": .16, "fshinL": -.12}
