"""The Ram: Battle Brother, modelled from concepts/ram.py.

build(M, serg=False, stripes=3) returns {part name: object}. Rest pose is
standing, arms hanging, facing +X. Joint names match build_greybox.py.
"""
import bisect
import math

import bpy
from mathutils import Vector

from forge import V, Y, Z, Part, at, lerp, sk

HIP, KNEE, ANKLE = 1.05, .58, .13            # leg joint heights
SH, EL, HA = V(-.14, .66, 1.60), V(-.14, .72, 1.20), V(-.14, .72, .82)
PAD_X = -.07              # shoulder set back so the visor shows from the side
WAIST = V(-.05, 0, 1.15)


def octo(xf, xb, w, z, cfx, cfy, cbx=None, cby=None, y=0.0):
    """Eight corners round the vertical axis. Facet 1 is left, 3 back, 5 right, 7 front."""
    cbx, cby = cbx or cfx, cby or cfy
    return [V(xf, y + w - cfy, z), V(xf - cfx, y + w, z), V(xb + cbx, y + w, z), V(xb, y + w - cby, z),
            V(xb, y - w + cby, z), V(xb + cbx, y - w, z), V(xf - cfx, y - w, z), V(xf, y - w + cfy, z)]


def limb(top, bot, prof, y=0.0):
    """Rings down a limb: prof rows are (0..1 along, forward, back, half width)."""
    top, bot = Vector(top), Vector(bot)
    out = []
    for u, f, b, w in prof:
        c = lerp(top, bot, u)
        k = min(f, b, w) * .42
        out.append([p + V(c.x, 0, 0) for p in octo(f, -b, w, c.z, k, k, y=c.y)])
    return out


def fist(p, c, s, M=None, ram=False):
    """Closed hand round a grip that runs along X."""
    c = Vector(c)
    p.slab(c + V(0, s * .012, .012), (.115, .115, .062), "gun", (0, s, 0), bevel=.012)
    for k in range(4):
        x = .042 - k * .028
        p.slab(c + V(x, 0, -.040), (.024, .046, .088), "suit", (0, s, 0), bevel=.008)
        p.slab(c + V(x, -s * .040, -.012), (.024, .062, .032), "suit", (0, s, 0), bevel=.008)
        p.slab(c + V(x, s * .046, -.022), (.022, .050, .016), "gun", (0, s, 0), bevel=.005)
    p.rod(c + V(.05, s * .02, .02), c + V(.075, -s * .035, -.015), .017, "suit", 8, .013)
    if ram:                 # knuckle ram hanging below the fist
        p.slab(c + V(0, s * .004, .035), (.165, .175, .165), "paint", (0, s, 0), bevel=.022)
        p.slab(c + V(0, s * .004, -.062), (.180, .036, .180), "gun", (0, s, 0), bevel=.010)
        for a in range(4):
            for b in (-1, 1):
                p.rod(c + V(-.063 + a * .042, b * .042, -.07), c + V(-.063 + a * .042, b * .042, -.125), .017, "metal", 8, .011, .003)
        for x in (-.055, .055):
            p.rivet(c + V(x, s * .088, .075), (0, s, 0), .009)
            p.rivet(c + V(x, s * .088, .0), (0, s, 0), .009)
        p.louvre(c + V(0, s * .088, .038), .075, .055, 3, (0, s, 0), d=.012)


def chainsword(p, h, L=.88, w=1.35, body="paint"):
    """Blade runs along +X from the hand h."""
    h = Vector(h)
    R = lambda x, z: (-(h.x + x), h.z + z)
    y = lambda t: (h.y - t, h.y + t)
    p.tube([h + V(-.20, 0, 0), h + V(-.02, 0, 0), h + V(.13, 0, 0)], [.021] * 3, "suit", 12, rings=(9, .10), smooth=False)
    p.rod(h + V(-.235, 0, 0), h + V(-.185, 0, 0), .033, "metal", 8, .028, .006)
    p.prism([R(.10, -.07 * w), R(.10, .07 * w), R(.17, .13 * w), R(.40, .13 * w), R(.48, .08 * w), R(.48, -.08 * w), R(.40, -.12 * w), R(.16, -.12 * w)], *y(.062), body, .014)
    for s in (1, -1):
        f = lambda t: (h.y + s * .055, h.y + s * t)
        p.prism([R(.185, -.075 * w), R(.185, .085 * w), R(.345, .085 * w), R(.345, -.075 * w)], *f(.071), "gun", .005)
        p.louvre(h + V(.265, s * .074, .005), .12, .13 * w, 5, (0, s, 0), d=.012)
        p.prism([R(.375, -.085 * w), R(.375, .09 * w), R(.40, .09 * w), R(.44, .055 * w), R(.44, -.055 * w), R(.40, -.085 * w)], *f(.069), "bone", .004)
        for x, z in ((.135, .055), (.135, -.055), (.36, .115), (.36, -.105), (.20, .115), (.20, -.105)):
            p.rivet(h + V(x, s * .062, z * w), (0, s, 0), .009)
        p.prism([R(.46, -.050 * w), R(.46, .050 * w), R(.44 + L * .92, .034 * w), R(.47 + L, 0), R(.44 + L * .92, -.034 * w)], h.y + s * .010, h.y + s * .023, "gun", .004)
        p.prism([R(.52, -.017 * w), R(.52, .017 * w), R(.40 + L * .9, .011 * w), R(.40 + L * .9, -.011 * w)], h.y + s * .020, h.y + s * .030, "bone", .003)
        for k in range(6):
            p.rivet(h + V(.57 + k * (L - .24) / 5, s * .029, 0), (0, s, 0), .008)
    for k in range(3):          # exhausts over the motor
        x = .20 + k * .055
        p.tube([h + V(x, 0, .12 * w), h + V(x - .012, 0, .165 * w), h + V(x - .07, 0, .195 * w)], [.014, .014, .016], "metal", 10)
    p.prism([R(.44, -.062 * w), R(.44, .062 * w), R(.44 + L * .94, .044 * w), R(.49 + L, 0), R(.44 + L * .94, -.044 * w)], *y(.013), "suit", .003)


LINKS = {True: 60, False: 45}       # Sergeant, brothers; every fifth link is bright


def saw(serg):
    """Bar length and width of a figure's saw."""
    return (1.22, 1.7) if serg else (.88, 1.35)


def chain_path(L, w):
    """Closed path of the chain in the hand's (x, z): out along the top, round the nose, back below.
    The hand end is hidden in the motor. Returns the points and the distance along at each."""
    x1, z1, tip, r = .44 + .94 * L, .042 * w, .485 + L, .030 * w
    th = math.atan2(z1, tip - x1)
    c = tip - r / math.sin(th)
    arc = [(math.pi / 2 - th) * (1 - k / 8) for k in range(17)]
    top = [(.36, .058 * w), (.44, .058 * w), (x1, z1)]
    q = top + [(c + r * math.cos(a), r * math.sin(a)) for a in arc] + [(x, -z) for x, z in top[::-1]] + top[:1]
    s = [0]
    for a, b in zip(q, q[1:]):
        s.append(s[-1] + math.dist(a, b))
    return q, s


def on_chain(path, s):
    """(x, z, turn about Y) of a link s metres along the chain; its teeth point out of the loop."""
    q, d = path

    def spot(s):
        s %= d[-1]
        k = bisect.bisect_right(d, s) - 1
        f = (s - d[k]) / (d[k + 1] - d[k])
        return [a + (b - a) * f for a, b in zip(q[k], q[k + 1])]
    (x, z), (xa, za), (xb, zb) = spot(s), spot(s - .022), spot(s + .022)
    return x, z, math.atan2(za - zb, xb - xa)


def link(p, w, bright):
    """One chain link and its raked tooth, running along +X with the cutting side up."""
    p.prism([(.017, 0), (-.017, 0), (-.035, .046 * w), (-.011, .032 * w)], -.0085, .0085, "metal", .002)
    if bright:
        p.slab(V(0, 0, -.001 * w), (.044, .026 * w, .044), "bone", (0, 1, 0), bevel=.003)
    else:
        p.slab(V(0, 0, -.004 * w), (.036, .016 * w, .037), "gun", (0, 1, 0), bevel=.002)


def add_chain(M, weapon, serg, name, share):
    """Hang the links on the saw. They are children of the weapon, not parts: detail.py runs them."""
    L, w = saw(serg)
    path, n = chain_path(L, w), LINKS[serg]
    old = {o.name[-2:]: o for o in share.children} if share else {}
    kinds = {}
    for k in range(n):
        bright = k % 5 == 0
        if old:
            me = old[f"{k:02d}"].data
        elif bright in kinds:
            me = kinds[bright]
        else:
            p = Part(M, (0, 0, 0))
            link(p, w, bright)
            ob = p.finish(f"{name}.link", weapon, crisp=19)
            me = kinds[bright] = ob.data
            bpy.data.objects.remove(ob)
        ob = bpy.data.objects.new(f"{name}.tooth{k:02d}", me)
        ob.parent, ob["at"] = weapon, k / n
        x, z, a = on_chain(path, k / n * path[1][-1])
        ob.location, ob.rotation_euler = (x, 0, z), (0, a, 0)
        bpy.context.scene.collection.objects.link(ob)


HULL = [octo(.26, -.20, .28, 1.20, .12, .12, .08, .08), octo(.45, -.27, .38, 1.30, .16, .15, .10, .10), octo(.625, -.35, .47, 1.56, .27, .18, .12, .12),
        octo(.600, -.36, .465, 1.60, .27, .18, .12, .12), octo(.580, -.36, .46, 1.79, .27, .18, .12, .12), octo(.585, -.355, .455, 1.825, .27, .19, .12, .12),
        octo(.40, -.28, .345, 1.985, .17, .15, .10, .10), octo(.21, -.15, .235, 2.07, .11, .09, .08, .08)]


def hull(p, serg):
    R = HULL
    on = p.on
    p.shell(R, "gun", .012)
    brow = "bone" if serg else "paint"
    # grille jaw: black recess, steel bars, bumper and lip
    for f, k in ((7, 6), (0, 3), (6, 3)):
        p.patch(R, f + .02, f + .98, 1.14, 1.90, "black", .002, bevel=0)
        for i in range(k):
            u = f + (i + .5) / k
            a, n = on(R, u, 1.10)
            b, _ = on(R, u, 1.93)
            p.rod(a + n * .012, b + n * .012, .0135, "metal", 10)
        p.patch(R, f, f + 1, .60, .97, "gun", .026, bevel=.010)
        p.patch(R, f, f + 1, 1.0, 1.15, "gun", .030, bevel=.008)
        p.patch(R, f + .02, f + .98, 1.86, 2.0, "paint", .026, bevel=.008)
        # visor: recess, lens, slats, hood
        p.patch(R, f, f + 1, 3.10, 3.92, "black", .001, bevel=0)
        p.patch(R, f, f + 1, 2.98, 3.36, "gun", .028, bevel=.007)
        p.patch(R, f - .01, f + 1.01, 3.70, 4.0, "gun", .062, bevel=.008)
        p.patch(R, f, f + 1, 4.05, 4.95, "gun", .040, bevel=.010)
    dead = serg
    p.patch(R, 7.55, 7.96, 3.455, 3.625, "dead" if dead else "visor", .010, bevel=.003)
    p.patch(R, 7.04, 7.45, 3.455, 3.625, "visor", .010, bevel=.003)
    p.patch(R, .04, .80, 3.455, 3.625, "dead" if dead else "visor", .010, bevel=.003)
    p.patch(R, 6.20, 6.96, 3.455, 3.625, "visor", .010, bevel=.003)
    for u in (7.25, 7.5, 7.75, .33, .66, 6.34, 6.67, 6.0, 7.0, 0.001, .999):
        a, n = on(R, u, 3.30)
        b, _ = on(R, u, 3.94)
        w = .013 if u in (7.5, 6.0, 7.0, .001, .999) else .0065
        p.rod(a + n * .014, b + n * .020, w, "gun", 8)
    # brow and roof, panel by panel
    for f in (7,):
        p.patch(R, f + .015, f + .485, 5.06, 5.93, brow, .026, cut=.06, bolts=.0095, bevel=.008)
        p.patch(R, f + .515, f + .985, 5.06, 5.93, brow, .026, cut=.06, bolts=.0095, bevel=.008)
        p.patch(R, f + .03, f + .97, 6.08, 6.92, "paint", .022, cut=.08, bolts=.008, bevel=.007)
    for f in (0, 6):
        p.patch(R, f + .03, f + .97, 5.06, 5.93, brow, .030, cut=.10, bolts=.0095, bevel=.008)
        p.patch(R, f + .30, f + .70, 5.30, 5.72, brow, .040, cut=.08, bevel=.005)
        p.patch(R, f + .06, f + .94, 6.08, 6.92, "paint", .022, cut=.10, bevel=.007)
    for f in (1, 5):
        for u0, u1 in ((.02, .48), (.52, .98)):
            p.patch(R, f + u0, f + u1, 5.06, 5.93, "paint", .024, cut=.08, bolts=.009, bevel=.007)
        p.patch(R, f + .03, f + .97, 6.08, 6.92, "paint", .020, cut=.08, bevel=.007)
        # flank under the arm: hatch, filler cap, seams
        p.patch(R, f + (.02 if f == 1 else .42), f + (.58 if f == 1 else .98), 1.06, 1.94, "paint", .026, cut=.07, bolts=.010, bevel=.008)
        p.patch(R, f + (.62 if f == 1 else .02), f + (.98 if f == 1 else .38), 1.06, 1.94, "paint2", .018, cut=.06, bevel=.006)
        p.patch(R, f + .06, f + .94, .15, .92, "paint2", .018, cut=.08, bevel=.006)
        p.patch(R, f + .03, f + .97, 3.06, 3.94, "paint2", .016, cut=.05, bevel=.006)
        a, n = on(R, f + (.80 if f == 1 else .20), 1.5)
        p.rod(a, a + n * .040, .036, "gun", 14, .034, .004)
        p.rivet(a + n * .040, n, .016)
    for f in (2, 3, 4):
        p.patch(R, f + .04, f + .96, 5.08, 5.92, "paint", .018, cut=.08, bevel=.006)
    top = [q + Z * .012 for q in R[-1]]
    c = sum(top, Vector()) / 8
    p.shell([[lerp(q, c, .06) - Z * .02 for q in top], [lerp(q, c, .16) + Z * .012 for q in top]], "paint", .006)
    p.shell([[lerp(q, c, .45) for q in top], [lerp(q, c, .52) + Z * .032 for q in top]], "gun", .006)
    # grab rail, lamps with a cable, tow hooks
    p.tube([V(.12, -.16, 2.05), V(.10, -.16, 2.13), V(-.10, -.16, 2.13), V(-.12, -.16, 2.04)], [.010] * 4, "metal", 10, smooth=False)
    p.slab(V(.30, .16, 2.105), (.150, .085, .10), "gun", (1, 0, .05), bevel=.010)
    for y in (.125, .195):
        p.rod(V(.345, y, 2.108), V(.362, y, 2.109), .029, "metal", 16, .031)
        p.rod(V(.350, y, 2.108), V(.366, y, 2.109), .023, "visor", 16)
    p.tube([V(.25, .16, 2.10), V(.12, .19, 2.10), V(.02, .17, 2.09), V(-.10, .12, 2.09)], [.0085] * 4, "suit", 8, rings=(20, .10))
    for s in (1, -1):
        p.tube([V(.42, s * .16, 1.265), V(.50, s * .16, 1.235), V(.505, s * .16, 1.185), V(.45, s * .16, 1.185)], [.0135] * 4, "metal", 10)
        p.tube([V(.22, s * .33, 1.30), V(.02, s * .42, 1.23), V(-.18, s * .40, 1.27), V(-.33, s * .28, 1.38)], [.021] * 4, "suit", 12, rings=(18, .10))
        p.tube([V(.10, s * .39, 1.36), V(-.08, s * .45, 1.30), V(-.24, s * .40, 1.37), V(-.34, s * .28, 1.48)], [.015] * 4, "rust", 10, rings=(20, .10))


def scars(p):
    """Three claw cuts across the Sergeant's brow, over the visor and into the jaw."""
    R = HULL
    for k in range(3):
        u = 6.42 + k * .17
        line = [(u + .24, 5.80), (u + .10, 5.15), (u + .02, 4.3)], [(u - .06, 2.02), (u - .16, 1.55)], [(u - .24, 1.0), (u - .32, .7)]
        for seg in line:
            q = [p.on(R, *c) for c in seg]
            h = .046 if seg is line[0] else .032
            p.tube([a + n * h for a, n in q], [.003, .0125, .004] if len(q) > 2 else [.011, .003], "black", 8, .02, smooth=False)
            p.tube([a + n * (h + .003) + V(0, .011, .004) for a, n in q], [.002, .0055, .002] if len(q) > 2 else [.005, .002], "metal", 6, .02, smooth=False)
    a, n = p.on(R, 7.75, 3.52)      # cracks in the dead half of the visor
    for dy, dz in ((.05, .012), (-.03, .016), (-.06, -.014), (.02, -.016)):
        p.tube([a + n * .012, a + n * .012 + V(0, dy, dz)], [.0025, .001], "metal", 6, .02, smooth=False)


def banner(p):
    """Pole and boom on the pack for the pennant."""
    p.tube([V(-.36, 0, 1.90), V(-.40, 0, 2.4), V(-.45, 0, 2.98)], [.018, .015, .012], "metal", 10, .05)
    p.rod(V(-.45, 0, 2.96), V(-.46, 0, 3.03), .020, "metal", 10, .004)
    p.rod(V(-.44, 0, 2.90), V(-.80, .02, 2.885), .010, "metal", 8)


FLAG = V(-.44, 0, 2.92)


def flag(p):
    """Torn pennant, streaming back; add_ripple() gives it its folds."""
    top, low = FLAG, V(-.42, .0, 2.50)
    n, m = 40, 18
    v = []
    for i in range(n + 1):
        q = i / n
        for j in range(m + 1):
            r = j / m
            torn = 1 - .30 * abs(math.sin(r * math.pi * 2.5)) - .06 * math.sin(r * 23)
            x = -.86 * q * torn
            v.append(lerp(top, low, r * (1 - .18 * q)) + V(x, .02 * math.sin(q * 17 + r * 3) * q ** .6, -.05 * q))
    f = [(i * (m + 1) + j, i * (m + 1) + j + 1, (i + 1) * (m + 1) + j + 1, (i + 1) * (m + 1) + j) for i in range(n) for j in range(m)]
    mark = lambda i, j: any(abs((i / n) - c - abs(j / m - .5) * .34) < .032 and .2 < j / m < .8 for c in (.16, .34))
    keep = [q for q in f if not mark(q[0] // (m + 1), q[0] % (m + 1))]
    sign = [q for q in f if mark(q[0] // (m + 1), q[0] % (m + 1))]
    p.mesh(v, keep, "bone", solid=.008)
    p.mesh(v, sign, "paint2", solid=.009)


def add_ripple(ob):
    """Shape keys: S and C are one wave a quarter turn apart, so mixing them makes it travel;
    sag is the slack when the air is still. S alone is the approved fold."""
    ob.shape_key_add(name="Basis")
    keys = {k: ob.shape_key_add(name=k) for k in ("S", "C", "sag")}
    for i, v in enumerate(ob.data.vertices):
        q, r = min(1, max(0, -v.co.x / .86)), min(1, max(0, -v.co.z / .42))
        a = .075 * q ** .6 * (.35 + .65 * r)        # the boom holds the top edge
        slack = max(0, q - .42)
        for k, d in (("S", (0, a * math.sin(7 * q + 1.2 * r), 0)), ("C", (0, a * math.cos(7 * q + 1.2 * r), 0)), ("sag", (.08 * slack, 0, -.20 * slack))):
            keys[k].data[i].co = v.co + Vector(d)
    for k in "SC":
        keys[k].slider_min, keys[k].slider_max = -2, 2
    keys["S"].value, keys["C"].value, keys["sag"].value = 1, 0, 0


def pack(p, serg):
    r = [octo(-.24, -.52, .29, 1.25, .05, .05, .06, .06), octo(-.24, -.62, .335, 1.40, .05, .05, .08, .08), octo(-.24, -.62, .33, 1.80, .05, .05, .08, .08), octo(-.24, -.46, .24, 1.96, .05, .05, .07, .07)]
    p.shell(r, "gun", .016)
    p.patch(r, 3.06, 3.94, 1.02, 1.98, "black", .002, bevel=0)
    for k in range(8):
        z = 1.415 + k * .052
        p.slab(V(-.632, 0, z), (.49, .030, .050), "metal", (-1, 0, .25), bevel=.004)
    for y in (-.12, .12):
        p.slab(V(-.652, y, 1.60), (.022, .44, .022), "gun", (-1, 0, 0), bevel=.004)
    p.patch(r, 3.05, 3.95, .15, .90, "paint", .018, cut=.07, bolts=.010)
    p.patch(r, 3.05, 3.95, 2.12, 2.90, "paint", .018, cut=.08, bolts=.009)
    for f in (2, 4):        # corner posts
        for v0, v1 in ((.12, .92), (1.06, 1.94), (2.08, 2.90)):
            p.patch(r, f + .10, f + .90, v0, v1, "paint2", .014, cut=.08, bolts=.008, bevel=.006)
    for f in (1, 5):
        p.patch(r, f + .08, f + .92, 1.08, 1.92, "paint", .016, cut=.08, bolts=.009)
        a, n = p.on(r, f + .5, 1.5)
        p.louvre(a + n * .018, .15, .20, 6, n, d=.014)
    for y in (-.13, .13):
        c = V(-.44, y, 1.90)
        p.tube([c, c + V(-.01, y * .10, .13), c + V(-.075, y * .3, .26)], [.040, .038, .043], "gun", 16, rings=(6, .06))
        d = V(-.45, y * .10, .55).normalized()
        e = c + V(-.075, y * .3, .26)
        p.rod(e - d * .02, e + d * .004, .034, "black", 14)
        p.rod(c, c + Z * .03, .052, "metal", 10, .046, .005)
    if serg:
        banner(p)
        return
    p.rod(V(-.30, -.22, 1.88), V(-.304, -.221, 1.97), .017, "gun", 8, .012)


WHIP = [V(-.30, -.22, 1.90), V(-.32, -.23, 2.16), V(-.37, -.24, 2.46)]


def whip(p, k):
    """One of the two lengths of the antenna."""
    q = [lerp(k / 2, (k + 1) / 2, i / 8) for i in range(9)]
    p.tube([at(WHIP, t) for t in q], [at([.009, .006, .004], t) for t in q], "metal", 8)
    if k:
        p.rod(WHIP[1] - Z * .012, WHIP[1] + Z * .012, .0085, "gun", 8, .007)


PAD_IN = [(-.16, 1.44), (-.22, 1.72), (-.08, 1.92), (.20, 1.94), (.38, 1.78), (.38, 1.52), (.20, 1.38)]


def pad(p, s, serg, stripes):
    sk = lambda q, y=0.0: V(PAD_X - q[0], y, q[1])
    main = "bone" if serg else "paint"
    c = V(PAD_X - .08, 0, 1.66)
    P = [sk(q) for q in PAD_IN]
    ring = lambda y, k, dz=0: [c + (q - c) * k + V(0, s * y, dz) for q in P]
    r = [ring(.42, .84), ring(.52, .97), ring(.73, .97, -.012), ring(.87, .80, -.035)]
    p.shell(r, "gun", .014)
    up = [(-.17, 1.635), (-.19, 1.735), (-.06, 1.90), (.19, 1.915), (.355, 1.77), (.355, 1.675), (.17, 1.625), (-.02, 1.605)]
    lo = [(-.15, 1.455), (-.175, 1.60), (-.02, 1.568), (.17, 1.588), (.36, 1.64), (.36, 1.53), (.19, 1.395)]
    shift = lambda pts: [(a - PAD_X, b) for a, b in pts]
    sq = lambda pts, k: [(.08 + (a - .08) * k, 1.63 + (b - 1.63) * k) for a, b in pts]
    p.prism(shift(sq(up, .92)), s * .84, s * .895, main, .012, .05)
    p.prism(shift(sq(up, .60)), s * .88, s * .905, main, .006, .04)
    p.prism(shift(sq(lo, .92)), s * .84, s * .895, "paint", .012, .05)
    if serg:
        for dz in (0, -.075):
            for a, b in (((-.03, 1.80), (.08, 1.735)), ((.08, 1.735), (.19, 1.81))):
                a, b = (sk(q, s * .904) + Z * dz for q in (a, b))
                p.slab((a + b) / 2, ((a - b).length + .02, .026, .008), "paint2", (0, s, 0), Vector((b - a).cross(Y)), .002)
    else:
        for k in range(stripes):
            x = .09 + (k - (stripes - 1) / 2) * .055
            p.slab(sk((x, 1.745), s * .905), (.026, .125, .008), "bone", (0, s, 0), bevel=.002)
    p.louvre(sk((.10, 1.49), s * .897), .17, .075, 3, (0, s, 0), d=.014)
    for q in ((-.12, 1.655), (.31, 1.69), (-.10, 1.49), (.30, 1.55), (-.045, 1.855), (.19, 1.865)):
        q = sq([q], .92)[0]
        p.rivet(sk(q, s * .892), (0, s, 0), .011)
    for f in range(7):          # rim plates, split fore and aft of the crown
        for v0, v1 in ((1.05, 1.95),):
            p.patch(r, f + .04, f + .96, v0, v1, main if f in (1, 2, 3) else "paint", .020, cut=.06, bolts=.008, bevel=.007)
        p.patch(r, f + .06, f + .94, .12, .90, "paint2", .010, cut=.06, bevel=.005)
        p.patch(r, f + .05, f + .95, 2.08, 2.86, main if f in (1, 2, 3) else "paint", .014, cut=.05, bevel=.006)
    # ribbed ram horn on the leading edge
    for k in range(4):
        g = 1 - k * .13
        y0, y1 = .50 + k * .012, .80 - k * .012
        p.prism([(a - PAD_X, b) for a, b in ((-.17 - k * .030, 1.725 + k * .012), (-.235 - k * .026, 1.755 + k * .012), (-.225 - k * .026, 1.85 - k * .014), (-.10 - k * .035, 1.91 - k * .022), (-.12 - k * .03, 1.84 - k * .01))],
                s * y0, s * y1, "metal", .009, .02 * g)


def torso_soft(p):
    p.tube([V(-.05, 0, 1.08), V(-.03, 0, 1.18), V(.0, 0, 1.30)], [.21, .20, .24], "suit", 32, squash=(1.15, .92), rings=(6, .045))
    for s in (1, -1):
        for x in (.11, -.17):
            a, b = V(x, s * .15, 1.10), V(x * .9, s * .19, 1.32)
            p.rod(a, lerp(a, b, .55), .024, "gun", 10)
            p.rod(lerp(a, b, .5), b, .013, "metal", 10)


def hips(p):
    r = [octo(.15, -.17, .14, .90, .05, .05), octo(.20, -.22, .27, 1.00, .07, .07), octo(.20, -.22, .27, 1.10, .07, .07)]
    p.shell(r, "suit", .012)
    b = [octo(.215, -.235, .295, 1.055, .07, .07), octo(.215, -.235, .295, 1.145, .07, .07)]
    p.shell(b, "gun", .010)
    p.slab(V(.225, 0, 1.10), (.13, .11, .035), "metal", bevel=.008)
    p.slab(V(.243, 0, 1.10), (.075, .058, .016), "gun", bevel=.004)
    for s in (1, -1):
        for x, y, n in ((.215, .155, (1, 0, 0)), (.185, .275, (1, 1, 0)), (-.02, .31, (0, 1, 0)), (-.14, .31, (0, 1, 0))):
            n = V(n[0], n[1] * s, 0)
            q = V(x, y * s, 1.095)
            p.slab(q, (.095, .125, .070), "suit", n, bevel=.012)
            p.slab(q + V(0, 0, .042) + n.normalized() * .010, (.099, .050, .074), "gun", n, bevel=.008)
            p.rivet(q + n.normalized() * .046 + V(0, 0, .028), n, .008)
        for k in range(2):      # layered tassets on the hip
            z = .985 - k * .085
            p.slab(V(.02, s * (.318 + .012 * (1 - k)), z), (.26 + k * .02, .125, .026), "paint", (0, s, .16), bevel=.009)
            p.slab(V(.215, s * .15, z), (.18, .125, .026), "paint", (1, s * .12, .16), bevel=.009)
            for x in (-.09, .13):
                p.rivet(V(x, s * (.338 + .012 * (1 - k)), z + .035), (0, s, .16), .009)
            for y in (.085, .215):
                p.rivet(V(.233, s * y, z + .035), (1, 0, .16), .008)
        p.slab(V(-.235, s * .13, .985), (.19, .17, .026), "paint", (-1, 0, .1), bevel=.009)
        p.louvre(V(-.252, s * .13, .985), .10, .08, 3, (-1, 0, .1), d=.014)


def thigh(p, s, y):
    j, k = V(-.0, y, HIP), V(0, y, KNEE)
    p.tube([j + Z * .02, lerp(j, k, .5), k], [.125, .115, .085], "suit", 24, rings=(12, .04))
    r = limb(j, k, [(.10, .105, .10, .115), (.32, .155, .125, .145), (.70, .135, .105, .130), (.86, .090, .070, .095)])
    p.shell(r, "gun", .010)
    for f in (7, 1, 5):
        p.patch(r, f + .03, f + .97, 1.05, 1.95, "paint", .022, cut=.08, bolts=.009, bevel=.008)
        p.patch(r, f + .05, f + .95, .12, .90, "paint", .016, cut=.06, bevel=.006)
        p.patch(r, f + .06, f + .94, 2.10, 2.85, "paint", .014, cut=.06, bevel=.006)
    for f in (0, 6, 2, 4):
        p.patch(r, f + .04, f + .96, 1.06, 1.94, "paint2", .012, bevel=.005)
        p.patch(r, f + .04, f + .96, .12, .90, "paint", .012, bevel=.005)
    f = 1 if s > 0 else 5
    a, n = p.on(r, f + .5, 1.5)
    p.louvre(a + n * .026, .085, .10, 4, n, d=.014)
    for dy in (-.05, .05):
        a, b = V(-.13, y + dy, HIP - .16), V(-.085, y + dy, KNEE + .01)
        p.rod(a, lerp(a, b, .55), .021, "gun", 10)
        p.rod(lerp(a, b, .5), b, .012, "metal", 10)


def shin(p, s, y):
    j, k = V(0, y, KNEE), V(0, y, ANKLE)
    p.tube([j + Z * .03, lerp(j, k, .5), k], [.085, .085, .070], "suit", 20, rings=(12, .04))
    r = limb(j, k, [(.13, .085, .075, .100), (.28, .130, .130, .145), (.58, .120, .140, .138), (.86, .085, .085, .105), (.95, .095, .090, .112)])
    p.shell(r, "gun", .010)
    for f in (7, 1, 5, 3):
        p.patch(r, f + .03, f + .97, 1.05, 1.95, "paint", .022, cut=.07, bolts=.009, bevel=.008)
        p.patch(r, f + .04, f + .96, 2.05, 2.92, "paint", .018, cut=.06, bevel=.007)
        p.patch(r, f + .02, f + .98, 3.05, 3.95, "bone", .010, bevel=.004)
    for f in (0, 6, 2, 4):
        p.patch(r, f + .04, f + .96, 1.06, 1.94, "paint2", .012, bevel=.005)
        p.patch(r, f + .04, f + .96, 2.06, 2.92, "paint", .012, bevel=.005)
    f = 1 if s > 0 else 5
    a, n = p.on(r, f + .5, 1.55)
    p.louvre(a + n * .026, .080, .075, 3, n, d=.014)
    # knee: bone cap standing proud, hub either side
    K = [(-.105, .665), (-.150, .635), (-.160, .575), (-.140, .505), (-.095, .490), (-.060, .56), (-.060, .64)]
    p.prism(K, y - .085, y + .085, "bone", .018)
    p.prism([(a - .010 if a < -.1 else a, b) for a, b in ((-.135, .620), (-.150, .575), (-.137, .530), (-.10, .53), (-.10, .62))], y - .048, y + .048, "bone", .008)
    p.rivet(V(.162, y, .575), (1, 0, 0), .016, "gun")
    for t in (1, -1):
        p.rod(V(0, y + t * .07, KNEE), V(0, y + t * .118, KNEE), .062, "gun", 18, .056, .006)
        p.rod(V(0, y + t * .11, KNEE), V(0, y + t * .130, KNEE), .026, "metal", 10, .022, .003)


def foot(p, s, y):
    rings = []
    for x, w, z in ((-.145, .085, .115), (-.10, .110, .175), (.05, .112, .180), (.17, .118, .105), (.265, .100, .070), (.285, .075, .050)):
        c = .024
        rings.append([V(x, y + a, b) for a, b in ((-w, .030), (w, .030), (w, z - c), (w - c * 1.4, z), (-w + c * 1.4, z), (-w, z - c))])
    p.shell(rings, "paint", .010)
    p.prism([(.165, .012), (.17, .044), (-.29, .044), (-.315, .034), (-.30, .010)], y - .122, y + .122, "suit", .006)
    for k in range(7):
        for t in (-1, 1):
            p.slab(V(-.135 + k * .066, y + t * .068, .008), (.095, .026, .036), "suit", (1, 0, 0), bevel=.004)
    for f in (1, 5):
        p.patch(rings, f + .08 if f == 1 else f + .1, f + .92, 1.06, 1.94, "paint2", .010, cut=.06, bolts=.008, bevel=.004)
    p.patch(rings, 3.05, 3.95, 2.06, 2.94, "paint2", .012, cut=.06, bolts=.008, bevel=.005)
    p.patch(rings, 3.05, 3.95, 3.06, 3.94, "gun", .014, cut=.05, bevel=.005)
    for t in (1, -1):
        p.rod(V(0, y + t * .09, ANKLE), V(0, y + t * .128, ANKLE), .036, "gun", 14, .032, .004)
        p.rivet(V(0, y + t * .128, ANKLE), (0, t, 0), .013)
    p.slab(V(-.150, y, .085), (.10, .085, .025), "gun", (-1, 0, .1), bevel=.006)


def uarm(p, s):
    a, b = V(SH.x, s * SH.y, SH.z), V(EL.x, s * EL.y, EL.z)
    p.tube([a, lerp(a, b, .5), b], [.105, .100, .080], "suit", 24, rings=(10, .045))
    r = limb(a, b, [(.36, .110, .105, .105), (.52, .125, .115, .118), (.84, .090, .090, .092)])
    p.shell(r, "gun", .008)
    for f in range(8):
        p.patch(r, f + .04, f + .96, 1.06, 1.94, "paint" if f % 2 else "paint2", .018 if f % 2 else .010, cut=.06 if f % 2 else 0, bolts=.008 if f % 2 else None, bevel=.006)
        p.patch(r, f + .04, f + .96, .10, .92, "paint", .010, bevel=.005)


def farm(p, s):
    a, b = V(EL.x, s * EL.y, EL.z), V(HA.x, s * HA.y, HA.z)
    p.tube([a, b], [.080, .062], "suit", 20, rings=(9, .045), smooth=False)
    r = limb(a, b, [(.10, .085, .085, .085), (.26, .125, .125, .120), (.60, .110, .105, .105), (.80, .078, .078, .078)])
    p.shell(r, "gun", .009)
    for f in range(8):
        o = f % 2
        p.patch(r, f + .04, f + .96, 1.05, 1.95, "paint" if o else "paint2", .020 if o else .012, cut=.07 if o else 0, bolts=.008 if o else None, bevel=.007)
        p.patch(r, f + .05, f + .95, 2.08, 2.90, "gun" if o else "paint", .010, bevel=.005)
        p.patch(r, f + .05, f + .95, .10, .90, "paint", .010, bevel=.005)
    f = 1 if s > 0 else 5
    q, n = p.on(r, f + .5, 1.5)
    p.slab(q + n * .024, (.095, .085, .014), "bone", n, bevel=.004)
    for t in (1, -1):
        p.rod(a + V(0, t * .07, 0), a + V(0, t * .112, 0), .055, "gun", 16, .050, .006)
        p.rod(a + V(0, t * .10, 0), a + V(0, t * .122, 0), .024, "metal", 10, .020, .003)
    fist(p, b, s, ram=s > 0)


def build(M, serg=False, stripes=3, name="Brother", share=None):
    """share: an earlier result whose meshes are reused, shoulder plates excepted."""
    root = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(root)
    if serg:
        root.scale = (1.08,) * 3
    out, org = {"root": root}, {"root": Vector()}

    def add(key, par, origin, *fns):
        if share and not key.startswith("pad"):
            ob = share[key].copy()
            ob.name, ob.parent = f"{name}.{key}", out[par]
            bpy.context.scene.collection.objects.link(ob)
            out[key], org[key] = ob, Vector(origin)
            return
        p = Part(M, origin)
        for f in fns:
            f(p)
        out[key], org[key] = p.finish(f"{name}.{key}", out[par], org[par], 19), Vector(origin)

    add("hip", "root", (0, 0, HIP), hips)
    add("torso", "hip", WAIST, torso_soft, lambda p: hull(p, serg), *([scars] if serg else []))
    add("pack", "torso", WAIST, lambda p: pack(p, serg))
    if serg:
        add("flag", "pack", FLAG, flag)
        add_ripple(out["flag"])
    else:
        add("whip", "pack", WHIP[0], lambda p: whip(p, 0))
        add("whip2", "whip", WHIP[1], lambda p: whip(p, 1))
    for k, s in (("L", 1), ("R", -1)):
        y = s * .185
        add("pad" + k, "torso", (SH.x, s * SH.y, SH.z), lambda p: pad(p, s, serg, stripes))
        add("uarm" + k, "torso", (SH.x, s * SH.y, SH.z), lambda p: uarm(p, s))
        add("farm" + k, "uarm" + k, (EL.x, s * EL.y, EL.z), lambda p: farm(p, s))
        add("thigh" + k, "hip", (0, y, HIP), lambda p: thigh(p, s, y))
        add("shin" + k, "thigh" + k, (0, y, KNEE), lambda p: shin(p, s, y))
        add("foot" + k, "shin" + k, (0, y, ANKLE), lambda p: foot(p, s, y))
    h = V(HA.x, -HA.y, HA.z)
    add("weapon", "farmR", h, lambda p: chainsword(p, h, *saw(serg)))
    add_chain(M, out["weapon"], serg, name, share and share["weapon"])
    return out


def ang(d):
    """Rotation about Y that swings a hanging limb to sketch direction d."""
    return math.atan2(d[0], -d[1])


def pose_run():
    """The charging pose from the concept board."""
    P = dict(hip=(.0, 1.05), kn=(-.44, .85), an=(-.36, .32), kf=(.24, .62), af=(.68, .52))
    d = lambda a, b: (P[b][0] - P[a][0], P[b][1] - P[a][1])
    a = {"torso": .10}
    a["thighR"] = ang(d("hip", "kn"))
    a["shinR"] = ang(d("kn", "an")) - a["thighR"]
    a["footR"] = -(a["thighR"] + a["shinR"]) - .12
    a["thighL"] = ang(d("hip", "kf"))
    a["shinL"] = ang(d("kf", "af")) - a["thighL"]
    a["footL"] = .25
    a["uarmR"], a["farmR"] = .72 - .10, -.86
    a["weapon"] = math.pi - .10 + .24 - (a["torso"] + a["uarmR"] + a["farmR"]) - math.pi * 2
    a["uarmL"], a["farmL"] = -.95 - .10, -.55
    return a


def pose_stand():
    a = {"torso": .03, "uarmR": .10, "farmR": -.28, "uarmL": .06, "farmL": -.30}
    for k, t in (("L", -.20), ("R", .10)):
        a["thigh" + k], a["shin" + k] = t, .14
        a["foot" + k] = -t - .14
    a["weapon"] = .62
    return a
