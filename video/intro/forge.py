"""Modelling toolkit for the approved designs (ram3d.py, hopper3d.py).

Points may be given in the concept sketches' own coordinates with sk():
the sketches face left, the models face +X, so x flips and y becomes z.
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

import characters

Y, Z = Vector((0, 1, 0)), Vector((0, 0, 1))
V = lambda *a: Vector(a)


def sk(p, y=0.0):
    return Vector((-p[0], y, p[1]))


def lerp(a, b, t):
    return a + (b - a) * t


def at(vals, t):
    """Smoothly sample a list of numbers or vectors at t in 0..1."""
    n = len(vals) - 1
    if n == 0:
        return vals[0]
    f = min(max(t, 0), 1) * n
    i = min(int(f), n - 1)
    f -= i
    p1, p2 = vals[i], vals[i + 1]
    p0 = vals[i - 1] if i else p1 * 2 - p2
    p3 = vals[i + 2] if i + 2 <= n else p2 * 2 - p1
    return (p1 * 2 + (p2 - p0) * f + (p0 * 2 - p1 * 5 + p2 * 4 - p3) * f * f + (p1 * 3 - p0 - p2 * 3 + p3) * f ** 3) * .5


def linear(vals, t):
    n = len(vals) - 1
    f = min(max(t, 0), 1) * n
    i = min(int(f), n - 1)
    return lerp(vals[i], vals[i + 1], f - i)


class Part(characters.Part):
    """One rigid piece. Build in rest-pose world space; origin is its joint."""
    chamfer = True          # single cut on every edge, never a soft roll

    def __init__(self, M, origin):
        super().__init__(M)
        self.o = Vector(origin)
        self.last = None

    def finish(self, name, parent=None, parent_origin=(0, 0, 0), crisp=50):
        bmesh.ops.translate(self.bm, verts=self.bm.verts, vec=-self.o)
        me = bpy.data.meshes.new(name)
        self.bm.to_mesh(me)
        self.bm.free()
        me.set_sharp_from_angle(angle=math.radians(crisp))     # flat plates stay flat
        for m in self.slots:
            me.materials.append(self.M[m])
        ob = bpy.data.objects.new(name, me)
        ob.location, ob.parent = self.o - Vector(parent_origin), parent
        bpy.context.scene.collection.objects.link(ob)
        return ob

    def mesh(self, verts, faces, mat, bevel=0.0, solid=0.0, keep=False):
        bm = bmesh.new()
        vs = [bm.verts.new(v) for v in verts]
        for f in faces:
            bm.faces.new([vs[i] for i in f])
        if keep:
            bm.normal_update()
            self.last = BVHTree.FromBMesh(bm)
        self.take(bm, mat, bevel, solid)

    # ------------------------------------------------------------ armour
    def prism(self, pts, a, b, mat, bevel=.008, inset=0.0, axis=None):
        """Sketch polygon given thickness from y=a to y=b; the b face may be inset."""
        P = [sk(p) for p in pts]
        c = sum(P, Vector()) / len(P)
        n = len(P)
        v = [p + Y * a for p in P] + [lerp(p, c, inset) + Y * b for p in P]
        f = [list(range(n)), list(range(n, 2 * n))] + [(k, (k + 1) % n, n + (k + 1) % n, n + k) for k in range(n)]
        self.mesh(v, f, mat, bevel)

    def shell(self, rings, mat, bevel=.008):
        n = len(rings[0])
        v = [p for r in rings for p in r]
        f = [list(range(n)), list(range(len(v) - n, len(v)))]
        f += [(j * n + k, j * n + (k + 1) % n, (j + 1) * n + (k + 1) % n, (j + 1) * n + k) for j in range(len(rings) - 1) for k in range(n)]
        self.mesh(v, f, mat, bevel)

    @staticmethod
    def on(rings, u, v):
        """Point and outward normal on a shell: u counts corners, v counts rings."""
        n = len(rings[0])
        j = min(max(int(math.floor(v)), 0), len(rings) - 2)
        i = int(math.floor(u))
        fu, fv = u - i, v - j
        A, B, C, D = rings[j][i % n], rings[j][(i + 1) % n], rings[j + 1][(i + 1) % n], rings[j + 1][i % n]
        p = lerp(lerp(A, B, fu), lerp(D, C, fu), fv)
        nn = (B - A + C - D).cross(D - A + C - B).normalized()
        mid = sum(rings[j], Vector()) / n * .5 + sum(rings[j + 1], Vector()) / n * .5
        return p, nn if nn.dot((A + B + C + D) / 4 - mid) > 0 else -nn

    def patch(self, rings, u0, u1, v0, v1, mat, t=.014, lift=0.0, bevel=.005, cut=.0, bolts=None, slope=.0):
        """Raised panel inside one facet. cut trims its corners, in facet units."""
        e = 1e-4
        c = cut
        q = [(u0 + c, v0), (u1 - c, v0), (u1, v0 + c), (u1, v1 - c), (u1 - c, v1), (u0 + c, v1), (u0, v1 - c), (u0, v0 + c)] if c else \
            [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
        nn = self.on(rings, (u0 + u1) / 2, (v0 + v1) / 2)[1]
        fix = lambda u, v: self.on(rings, min(max(u, math.floor(u0 + e)), math.floor(u0 + e) + 1 - e), min(max(v, math.floor(v0 + e)), math.floor(v0 + e) + 1 - e))[0]
        P = [fix(*k) for k in q]
        mid = sum(P, Vector()) / len(P)
        n = len(P)
        vs = [p - nn * .012 for p in P] + [lerp(p, mid, slope) + nn * (lift + t) for p in P]
        self.mesh(vs, [list(range(n)), list(range(n, 2 * n))] + [(k, (k + 1) % n, n + (k + 1) % n, n + k) for k in range(n)], mat, bevel)
        if bolts:
            for a in (0, 1):
                for b in (0, 1):
                    p = lerp(lerp(fix(u0, v0), fix(u1, v0), a), lerp(fix(u0, v1), fix(u1, v1), a), b)
                    d = mid - p
                    self.rivet(p + d.normalized() * min(.034 + cut * .02, d.length * .5) + nn * (lift + t), nn, bolts)

    def rivet(self, p, n, r=.008, mat="metal", h=.5):
        n = Vector(n).normalized()
        self.rod(p - n * .004, p + n * r * h, r, mat, 8, r * .75)

    def rod(self, a, b, r, mat, n=12, r1=None, bevel=0.0):
        a, b = Vector(a), Vector(b)
        n = max(n, 20) if r > .012 else n
        t = (b - a).normalized()
        s = t.orthogonal().normalized()
        w = t.cross(s)
        ring = lambda c, q: [c + (s * math.cos(k * math.tau / n) + w * math.sin(k * math.tau / n)) * q for k in range(n)]
        self.shell([ring(a, r), ring(b, r if r1 is None else r1)], mat, bevel)

    def slab(self, c, size, mat, n=None, up=None, bevel=.005, top=1.0):
        """Box at c, size (across, up, deep), its deep side facing n."""
        n = Vector(n or (1, 0, 0)).normalized()
        up = Vector(up or (0, 0, 1))
        up = (up - n * up.dot(n)).normalized()
        s = up.cross(n)
        c = Vector(c)
        w, h, d = (k / 2 for k in size)
        r = lambda z, k: [c + s * w * a * k + up * h * b * k + n * z for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        self.shell([r(-d, 1), r(d, top)], mat, bevel)

    def louvre(self, c, w, h, k, n, up=None, frame="gun", mat="metal", d=.02):
        n = Vector(n).normalized()
        up = Vector(up or (0, 0, 1))
        up = (up - n * up.dot(n)).normalized()
        self.slab(c, (w, h, d), frame, n, up, .004)
        for i in range(k):
            y = ((i + .5) / k - .5) * h * .84
            self.slab(Vector(c) + up * y + n * d * .55, (w * .8, h / k * .42, d * .7), mat, n - up * .5, up, .002)

    # ------------------------------------------------------------ soft and grown
    def tube(self, path, rad, mat, sides=16, step=.012, squash=(1, 1), flutes=None, rings=None, laps=None, ref=None, smooth=True, keep=False, cap=True):
        """Path with varying radius. flutes=(count, depth) run along it, rings=(count,
        depth) round it, laps=(count, depth) overlap like tail armour."""
        P = [Vector(p) for p in path]
        f = at if smooth else linear
        L = sum((b - a).length for a, b in zip(P, P[1:]))
        n = max(4, int(L / step))
        if rings:
            n = max(n, rings[0] * 6)
        if laps:
            n = max(n, laps[0] * 6)
        pts = [f(P, i / n) for i in range(n + 1)]
        t0 = (pts[1] - pts[0]).normalized()
        s = Vector(ref) if ref else (Y if abs(t0.y) < .8 else Z)
        verts = []
        # flesh ends in a dome, not a saw cut: (sample, push along, radius factor)
        dome = [(math.sin(a), math.cos(a)) for a in (1.45, 1.1, .75, .4)]
        lo, hi = (mat == "hide" and f(rad, e) > .012 for e in (0, 1))
        rows = [(0, -x * .8, y) for x, y in dome] * lo + [(i, 0, 1) for i in range(n + 1)] + [(n, x * .8, y) for x, y in dome[::-1]] * hi
        for i, push, shrink in rows:
            p = pts[i]
            t = (pts[min(i + 1, n)] - pts[max(i - 1, 0)]).normalized()
            s = (s - t * s.dot(t)).normalized()
            w = t.cross(s)
            q = i / n
            r = max(f(rad, q), .0006)
            p = p + t * push * r
            r *= shrink
            if rings:
                r *= 1 + rings[1] * math.cos(q * rings[0] * math.tau)
            if laps:
                x = q * laps[0] % 1
                r *= 1 + laps[1] * (min(x * 5, 1) * (1 - x * .75) - .4)
            for k in range(sides):
                a = k * math.tau / sides
                g = r * (1 + (flutes[1] * math.cos(a * flutes[0] + math.sin(q * 5) * .5) if flutes else 0))
                verts.append(p + s * math.cos(a) * g * squash[0] + w * math.sin(a) * g * squash[1])
        faces = [(j * sides + k, j * sides + (k + 1) % sides, (j + 1) * sides + (k + 1) % sides, (j + 1) * sides + k) for j in range(len(rows) - 1) for k in range(sides)]
        if cap:
            faces += [list(range(sides)), list(range(len(verts) - sides, len(verts)))]
        self.mesh(verts, faces, mat, keep=keep)
        return pts

    def spike(self, pts, r, mat="claw", sides=8, flat=1.0, ref=None, step=.012):
        """Curved horn that thins to a point."""
        self.tube(pts, [r, r * .82, r * .5, r * .03], mat, sides, step, (flat, 1), ref=ref)

    def body(self, secs, mat, sides=36, n=40, keel=0.0, ribs=None, e=2.0, keep=True):
        """Loft through (top point, bottom point, half width) in sketch coordinates."""
        T, B, W = [sk(s[0]) for s in secs], [sk(s[1]) for s in secs], [s[2] for s in secs]
        verts = []
        for i in range(n + 1):
            q = i / n
            a, b, w = at(T, q), at(B, q), max(at(W, q), .0006)
            c, h = (a + b) / 2, (a - b) / 2
            for k in range(sides):
                g = k * math.tau / sides
                x, z = characters.pw(math.cos(g), e), characters.pw(math.sin(g), e)
                m = 1 + (ribs[1] * math.cos(g * ribs[0]) if ribs else 0) + keel * math.exp(-((g - math.pi / 2) / .13) ** 2)
                verts.append(c + Y * w * x * m + h * z * m)
        faces = [(j * sides + k, j * sides + (k + 1) % sides, (j + 1) * sides + (k + 1) % sides, (j + 1) * sides + k) for j in range(n) for k in range(sides)]
        faces += [list(range(sides)), list(range(n * sides, (n + 1) * sides))]
        self.mesh(verts, faces, mat, keep=keep)

    def find(self, x, z, side):
        """Point and normal where a sideways ray meets the last kept surface."""
        p, n, *_ = self.last.ray_cast(Vector((-x, side * 2, z)), Vector((0, -side, 0)))
        return (p, n if n.y * side > 0 else -n) if p else (None, None)

    def leaf(self, spine, widths, up, mat, th=.012, curl=.35, ribs=(7, .10), n=34, m=22, sharp=True):
        """Ribbed blade-shaped plate: thick at the midrib, thin at the rim."""
        P = [Vector(p) for p in spine]
        U = [Vector(u).normalized() for u in (up if isinstance(up[0], (tuple, list, Vector)) else [up])]
        top, bot = [], []
        for i in range(n + 1):
            q = i / n
            p, w = at(P, q), max(at(widths, q), .001)
            t = (at(P, min(q + .01, 1)) - at(P, max(q - .01, 0))).normalized()
            u = at(U, q).normalized()
            u = (u - t * u.dot(t)).normalized()
            s = t.cross(u)
            for j in range(m + 1):
                x = j / m * 2 - 1
                rg = ribs[1] * w * math.cos(x * math.pi * ribs[0]) * (1 - abs(x) ** 6) * min(1, q * 6) * .5
                h = -curl * w * x * x + rg + (.16 * w * math.exp(-(x / .10) ** 2) if sharp else 0)
                c = p + s * w * x + u * h
                top.append(c)
                bot.append(c - u * (th * (1 - .85 * x * x) * min(1, .2 + w * 18) + rg * .5))
        k = (n + 1) * (m + 1)
        idx = lambda i, j: i * (m + 1) + j
        f = [(idx(i, j), idx(i, j + 1), idx(i + 1, j + 1), idx(i + 1, j)) for i in range(n) for j in range(m)]
        f += [tuple(k + a for a in q) for q in f]
        rim = [idx(0, j) for j in range(m + 1)] + [idx(i, m) for i in range(1, n + 1)] + [idx(n, j) for j in range(m - 1, -1, -1)] + [idx(i, 0) for i in range(n - 1, 0, -1)]
        f += [(a, b, k + b, k + a) for a, b in zip(rim, rim[1:] + rim[:1])]
        self.mesh(top + bot, f, mat)

    def saddle(self, a, b, up, r0, r1, arc, mat, ribs=(9, .035), point=.5, th=.010, lift=(0, .02), n=12, m=44):
        """Plate wrapped over a tail from a to b, drawn out to a point behind."""
        a, b = Vector(a), Vector(b)
        t = (b - a).normalized()
        u = (Vector(up) - t * Vector(up).dot(t)).normalized()
        s = t.cross(u)
        L = (b - a).length
        verts = []
        for i in range(n + 1):
            q = i / n
            for j in range(m + 1):
                x = j / m * 2 - 1
                reach = L * (1 + point * math.exp(-(x * 3.2) ** 2) - .28 * abs(x) ** 1.5 + .05 * math.cos(x * math.pi * ribs[0]))
                r = lerp(r0, r1, q) + lerp(lift[0], lift[1], q * q)
                r *= 1 + ribs[1] * math.cos(x * math.pi * ribs[0]) * min(1, .3 + q) + .08 * math.exp(-(x / .06) ** 2)
                g = arc * x * (1 - .12 * q)
                verts.append(a + t * reach * q + u * math.cos(g) * r + s * math.sin(g) * r)
        f = [(i * (m + 1) + j, i * (m + 1) + j + 1, (i + 1) * (m + 1) + j + 1, (i + 1) * (m + 1) + j) for i in range(n) for j in range(m)]
        self.mesh(verts, f, mat, solid=th)
