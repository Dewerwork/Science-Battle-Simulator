"""Animated chapter cards for the "seven layers of madness" (Blender, Cycles).

    python cards.py                      render and encode all seven cards to out/
    python cards.py --cards 3            only layer 3
    python cards.py --cards 3 --frames 20,60,100   graded stills to out/stills/
    python cards.py --scale 50 --samples 8         quick preview quality

Frames are kept as EXR in out/exr/ and skipped when they exist, so a run can be resumed.
Needs: pip install bpy opencv-python-headless pillow, and ffmpeg.
"""
import argparse
import math
import os
import subprocess
import sys

import bpy
import bmesh
import cv2
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument('--cards', default='1,2,3,4,5,6,7')
ap.add_argument('--frames', default='')
ap.add_argument('--scale', type=int, default=100)
ap.add_argument('--samples', type=int, default=16)
ap.add_argument('--force', action='store_true')
ap.add_argument('--render-only', action='store_true')
args = ap.parse_args(argv)

rng = np.random.default_rng(7)
PI = math.pi
NT = 61  # points along each half ring
FPS, DUR = 30, 4.0
NF = int(FPS * DUR)

# name, subtitle, height, colour (linear), glitch amount on the card
LAYERS = [
    ('CURIOSITY', '"Just a quick look"', 1.5, (0.03, 1.0, 0.2), 0.0),
    ('DELUSION', '"I can stop anytime"', 1.7, (0.22, 1.0, 0.1), 0.04),
    ('VERTIGO', '"How deep does this go?"', 3.0, (0.6, 1.0, 0.06), 0.12),
    ('OBSESSION', '"It all connects"', 1.9, (1.0, 0.62, 0.03), 0.08),
    ('MANIA', '"The numbers are talking"', 2.0, (1.0, 0.16, 0.03), 0.22),
    ('OBLIVION', '"..."', 1.8, (0.42, 0.1, 0.1), 0.5),
    ('TRANSCENDENCE', '"It was this simple all along"', 2.4, (1.0, 0.82, 0.5), 0.0),
]
ZTOP = [0.0]
for L in LAYERS:
    ZTOP.append(ZTOP[-1] - L[2])


def radius(k, th, u):
    """Wall radius of layer k at angle th and depth fraction u (0 top, 1 bottom)."""
    th, u = np.broadcast_arrays(np.asarray(th, float), np.asarray(u, float))
    if k == 0:
        return 2.3 - 0.15 * u
    if k == 1:
        return 2.05 + 0.3 * np.sin(3 * th + 5 * u)
    if k == 2:
        return 1.9 + 1.7 * np.sin(PI * u ** 0.8) ** 0.35
    if k == 3:
        return 1.4 + 0.0 * u
    if k == 4:
        return 1.9 + 0.3 * np.sin(7 * th + 9 * u) + 0.18 * np.sin(23 * th + 31 * u) * np.sin(17 * u + 5 * th)
    if k == 5:
        return 1.7 + 0.2 * np.sin(2 * th + 3 * u)
    return 0.5 + 7.0 * u ** 1.8


def wall(k, th, u):
    r = radius(k, th, u)
    z = ZTOP[k] - LAYERS[k][2] * np.asarray(u, float)
    return np.stack(np.broadcast_arrays(r * np.cos(th), r * np.sin(th), z), axis=-1)


# ---------------------------------------------------------------- scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
col = scene.collection
world = bpy.data.worlds.new('World')
scene.world = world
world.use_nodes = True
world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.0008, 0.003, 0.002, 1)


def add_obj(name, data):
    ob = bpy.data.objects.new(name, data)
    col.objects.link(ob)
    return ob


def additive_mat(name, gain, rim=False):
    """Pure light tinted by the object colour; object alpha is the brightness."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    oi = nt.nodes.new('ShaderNodeObjectInfo')
    mul = nt.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    nt.links.new(oi.outputs['Alpha'], mul.inputs[0])
    mul.inputs[1].default_value = gain
    strength = mul.outputs[0]
    if rim:
        lw = nt.nodes.new('ShaderNodeLayerWeight')
        lw.inputs['Blend'].default_value = 0.35
        m2 = nt.nodes.new('ShaderNodeMath')
        m2.operation = 'MULTIPLY_ADD'
        nt.links.new(lw.outputs['Facing'], m2.inputs[0])
        m2.inputs[1].default_value = 1.0
        m2.inputs[2].default_value = 0.12
        m3 = nt.nodes.new('ShaderNodeMath')
        m3.operation = 'MULTIPLY'
        nt.links.new(m2.outputs[0], m3.inputs[0])
        nt.links.new(strength, m3.inputs[1])
        strength = m3.outputs[0]
    em = nt.nodes.new('ShaderNodeEmission')
    nt.links.new(oi.outputs['Color'], em.inputs['Color'])
    nt.links.new(strength, em.inputs['Strength'])
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    add = nt.nodes.new('ShaderNodeAddShader')
    nt.links.new(tr.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs['Surface'])
    return mat


MAT_LINE = additive_mat('line', 5.0)
MAT_FILL = additive_mat('fill', 0.5, rim=True)
OBJS = []  # (object, layer index or None, base brightness, thickness factor)


def add_lines(name, lines, color, base, layer=None, thick=1.0):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = 0.02
    cu.bevel_resolution = 0
    for pts in lines:
        pts = np.asarray(pts, float)
        if len(pts) < 2:
            continue
        sp = cu.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        sp.points.foreach_set('co', np.c_[pts, np.ones(len(pts))].ravel())
    cu.materials.append(MAT_LINE)
    ob = add_obj(name, cu)
    ob.color = (*color, base)
    OBJS.append((ob, layer, base, thick))
    return ob


def broken(lines, keep, lo=3, hi=7, jitter=0.0):
    """Chop polylines into short pieces and drop most of them."""
    out = []
    for pts in lines:
        i = 0
        while i < len(pts) - 1:
            n = int(rng.integers(lo, hi))
            if rng.random() < keep:
                seg = np.array(pts[i:i + n + 1], float)
                out.append(seg + rng.normal(0, jitter, 3))
            i += n
    return out


# ---------------------------------------------------------------- the pit
TH = np.linspace(0, PI, NT)
RINGS = [5, 6, 6, 30, 7, 8, 7]
VERTS = [13, 11, 21, 7, 11, 13, 17]
for k, (name, sub, h, colr, _) in enumerate(LAYERS):
    us = np.linspace(0, 1, RINGS[k])
    uu = np.linspace(0, 1, 40)
    rings = [wall(k, TH, u) for u in us]
    verts = []
    for th0 in np.linspace(0, PI, VERTS[k]):
        th = th0 + (1.5 * uu if k == 1 else 0.0) + (0.25 * np.sin(9 * uu + th0 * 5) if k == 4 else 0.0)
        th = np.broadcast_to(th, uu.shape)
        ok = (th >= 0) & (th <= PI)
        verts.append(wall(k, th[ok], uu[ok]))
    # cut faces of the cross section, and the ledge down to the next layer
    edges = [wall(k, 0.0, uu), wall(k, PI, uu)]
    if k < 5:
        for th in (0.0, PI):
            a, b = wall(k, th, 1.0), wall(k + 1, th, 0.0)
            edges.append(np.array([a, b]))
    if k == 4:
        rings = broken(rings, 0.85, 6, 14, 0.02)
    if k == 5:
        rings, verts, edges = broken(rings, 0.4, 3, 7, 0.05), broken(verts, 0.35, 3, 7, 0.05), broken(edges, 0.6, 3, 6, 0.03)
        dust = []
        for _ in range(60):  # the scan falling apart
            p = np.array([rng.uniform(-4.5, 4.5), rng.uniform(0, 2.5), rng.uniform(ZTOP[6] - 0.3, ZTOP[5] + 0.4)])
            d = rng.normal(0, 1, 3)
            dust.append(np.array([p, p + d / np.linalg.norm(d) * rng.uniform(0.05, 0.22)]))
        add_lines('L6dust', dust, colr, 0.5, k)
    add_lines(f'L{k + 1}rings', rings, colr, 0.3, k, 0.8)
    add_lines(f'L{k + 1}verts', verts, colr, 0.14, k, 0.6)
    add_lines(f'L{k + 1}edges', edges, colr, 1.2, k, 1.5)

    if False:
        rays = []
        for th in np.linspace(0, PI, 21):
            for el in (0.25, 0.6, 1.0, 1.35):
                d = np.array([math.cos(th) * math.sin(el), math.sin(th) * math.sin(el), -math.cos(el)])
                rays.append(np.array([[0, 0, ZTOP[6] - 0.15] + d * 0.5, [0, 0, ZTOP[6] - 0.15] + d * 7.0]))
        add_lines('L7rays', rays, colr, 0.08, k, 0.6)

    if k != 5:  # faint surface so the wall reads as solid
        bm = bmesh.new()
        gu = np.linspace(0, 1, 24)
        grid = [[bm.verts.new(tuple(wall(k, th, u))) for th in TH] for u in gu]
        for i in range(len(gu) - 1):
            for j in range(NT - 1):
                bm.faces.new((grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j]))
        me = bpy.data.meshes.new(f'L{k + 1}fill')
        bm.to_mesh(me)
        bm.free()
        me.materials.append(MAT_FILL)
        ob = add_obj(f'L{k + 1}fill', me)
        ob.color = (*colr, 0.3)
        OBJS.append((ob, k, 0.3, None))

# ---------------------------------------------------------------- what lives in each layer
def A(*pts):
    return np.array(pts, float)


def xf(lines, at=(0, 0, 0), rz=0.0, rx=0.0, ry=0.0, s=1.0):
    cz, sz, cx, sx, cy, sy = math.cos(rz), math.sin(rz), math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry)
    m = (np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
         @ np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]]))
    return [np.asarray(l, float) @ m.T * s + np.asarray(at, float) for l in lines]


def circle(r, n=28, a0=0.0, a1=2 * PI):
    a = np.linspace(a0, a1, n + 1)
    return np.stack([r * np.cos(a), r * np.sin(a), 0 * a], -1)


def box(sx, sy, sz):
    x, y = sx / 2, sy / 2
    b = A((-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0), (-x, -y, 0))
    t = b + [0, 0, sz]
    return [b, t] + [A(b[i], t[i]) for i in range(4)]


def rope(a, b, sag=0.3, n=18):
    t = np.linspace(0, 1, n)[:, None]
    p = a + (b - a) * t
    p[:, 2] -= sag * 4 * t[:, 0] * (1 - t[:, 0])
    return p


def bridge(a, b, sag=0.3):
    d = b - a
    off = A(-d[1], d[0], 0) / max(1e-6, math.hypot(d[0], d[1])) * 0.05
    r1, r2 = rope(a + off, b + off, sag), rope(a - off, b - off, sag)
    return [r1, r2] + [A(r1[i], r2[i]) for i in range(0, len(r1), 2)]


def tent(s=0.3):
    w, l, h = s, s * 1.4, s * 0.8
    return [A((-w, -l, 0), (0, -l, h), (w, -l, 0), (-w, -l, 0)), A((-w, l, 0), (0, l, h), (w, l, 0), (-w, l, 0)),
            A((0, -l, h), (0, l, h)), A((-w, -l, 0), (-w, l, 0)), A((w, -l, 0), (w, l, 0))]


def lattice(h, w=0.1, n=8):
    lines = [A((sx * w, sy * w, 0), (sx * w, sy * w, h)) for sx in (-1, 1) for sy in (-1, 1)]
    zig = np.array([[(-w if i % 2 else w), -w, h * i / n] for i in range(n + 1)])
    lines += [zig, zig * [1, -1, 1]]
    return lines


def crane(h, jib, drop):
    lines = lattice(h) + xf(lattice(jib + 0.5, 0.06, 12), at=(-0.5, 0, h), ry=PI / 2)
    lines += [A((0, 0, h), (0, 0, h + 0.5)), A((jib, 0, h), (0, 0, h + 0.5), (-0.5, 0, h))]
    lines += [A((jib - 0.1, 0, h), (jib - 0.1, 0, h - drop))] + xf([circle(0.09, 8)], at=(jib - 0.1, 0, h - drop), rx=PI / 2)
    return lines


def figure(s=0.26):
    return [A((-0.25 * s, 0, 0), (0, 0, 0.72 * s), (0.25 * s, 0, 0), (-0.25 * s, 0, 0))] + xf([circle(0.16 * s, 8)], at=(0, 0, 0.9 * s), rx=PI / 2)


def tree(s=0.3):
    tri = lambda z0, w, h: A((-w, 0, z0), (0, 0, z0 + h), (w, 0, z0), (-w, 0, z0))
    l = [A((0, 0, 0), (0, 0, 0.3 * s)), tri(0.3 * s, 0.35 * s, 0.5 * s), tri(0.6 * s, 0.25 * s, 0.45 * s)]
    return l + xf(l[1:], rz=PI / 2)


def arch(w, h):
    a = np.linspace(PI, 0, 9)
    top = np.stack([w / 2 * np.cos(a), 0 * a, h - w / 2 + w / 2 * np.sin(a)], -1)
    return [np.vstack([A((-w / 2, 0, 0)), top, A((w / 2, 0, 0))])]


def desk(s=0.35):
    l = box(s, s * 0.55, s * 0.5)
    l += [A((s * 0.35, 0, s * 0.5), (s * 0.35, 0, s * 0.85), (s * 0.1, 0, s * 1.0), (0.0, 0, s * 0.88))]  # lamp
    l += [A((-s * 0.3, -s * 0.15, s * 0.51), (-s * 0.02, -s * 0.15, s * 0.51), (-s * 0.02, s * 0.15, s * 0.51), (-s * 0.3, s * 0.15, s * 0.51), (-s * 0.3, -s * 0.15, s * 0.51))]
    return l


def island(r):
    n = 9
    a = np.linspace(0, 2 * PI, n + 1)
    rr = r * (0.75 + 0.35 * rng.random(n))
    rr = np.append(rr, rr[0])
    top = np.stack([rr * np.cos(a), rr * np.sin(a), 0 * a], -1)
    mid = top * 0.85 + [0, 0, -0.16 * r]
    low = top * 0.4 + [0, 0, -0.42 * r]
    return [top, mid, low] + [A(top[i], mid[i], low[i]) for i in range(n)]


def stalactite(r, length):
    c = circle(r, 7)
    return [c] + [A(c[i], (0, 0, -length)) for i in range(7)]


def gear(r, teeth):
    n = teeth * 4
    a = np.linspace(0, 2 * PI, n + 1)
    rr = np.where((np.arange(n + 1) // 2) % 2 == 0, r, r * 0.86)
    lines = [np.stack([rr * np.cos(a), rr * np.sin(a), 0 * a], -1), circle(r * 0.62), circle(r * 0.16, 10)]
    lines += [A((0.16 * r * math.cos(t), 0.16 * r * math.sin(t), 0), (0.62 * r * math.cos(t), 0.62 * r * math.sin(t), 0)) for t in np.arange(6) * PI / 3]
    return xf(lines, rx=PI / 2)


def die(s):
    h = s / 2
    l = xf(box(s, s, s), at=(0, 0, -h))
    pip = lambda: [circle(0.09 * s, 8)]
    for x, z in ((-.25, -.25), (.25, .25), (0, 0), (-.25, .25), (.25, -.25)):
        l += xf(pip(), at=(x * s, -h, z * s), rx=PI / 2)
    for x, y in ((-.25, -.25), (0, 0), (.25, .25)):
        l += xf(pip(), at=(x * s, y * s, h))
    for y, z in ((-.2, .2), (.2, -.2)):
        l += xf(pip(), at=(h, y * s, z * s), ry=PI / 2)
    return l


SEG = {'a': ((0, 2), (1, 2)), 'b': ((1, 2), (1, 1)), 'c': ((1, 1), (1, 0)), 'd': ((0, 0), (1, 0)), 'e': ((0, 1), (0, 0)), 'f': ((0, 2), (0, 1)), 'g': ((0, 1), (1, 1))}
DIG = ['abcdef', 'bc', 'abged', 'abgcd', 'fgbc', 'afgcd', 'afgedc', 'abc', 'abcdefg', 'abcdfg']


def digit(n, s):
    return [A((SEG[c][0][0] * s, 0, SEG[c][0][1] * s), (SEG[c][1][0] * s, 0, SEG[c][1][1] * s)) for c in DIG[n]]


def clip(lines, zmin):
    out = []
    for l in lines:
        cur = []
        for p in l:
            if p[2] >= zmin:
                cur.append(p)
            else:
                if len(cur) > 1:
                    out.append(np.array(cur))
                cur = []
        if len(cur) > 1:
            out.append(np.array(cur))
    return out


def ow(k, th, u, inset=0.0):
    r = float(radius(k, th, u)) - inset
    return A(r * math.cos(th), r * math.sin(th), ZTOP[k] - LAYERS[k][2] * u)


def ledge(k, u, th0, th1, depth, rail=True):
    th = np.linspace(th0, th1, 24)
    outer = np.array([ow(k, t, u) for t in th])
    inner = np.array([ow(k, t, u, depth) for t in th])
    lines = [outer, inner, A(outer[0], inner[0]), A(outer[-1], inner[-1])]
    if rail:
        lines += [inner + [0, 0, 0.1]] + [A(p, p + [0, 0, 0.1]) for p in inner[::4]]
    return lines


def stairs(a, b, n=9):
    pts = [a]
    for i in range(n):
        p = a + (b - a) * (i + 1) / n
        pts += [np.array([p[0], p[1], pts[-1][2]]), p]
    return [np.array(pts)]


def ladder(top, length, w=0.06):
    l = [A(top + [-w, 0, 0], top + [-w, 0, -length]), A(top + [w, 0, 0], top + [w, 0, -length])]
    return l + [A(top + [-w, 0, -z], top + [w, 0, -z]) for z in np.arange(0.05, length, 0.09)]


MAT_SOLID = additive_mat('solid', 1.0)
ANIM = []  # (objects, location, rotation, spin per second, bob)


def add_solid(name, faces, color, base, layer):
    bm = bmesh.new()
    for f in faces:
        bm.faces.new([bm.verts.new(tuple(p)) for p in f])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(MAT_SOLID)
    ob = add_obj(name, me)
    ob.color = (*color, base)
    OBJS.append((ob, layer, base, None))
    return ob


def moving(name, lines, faces, k, at, rot, spin, bob=0.0, base=1.5):
    """A landmark built around the origin so it can turn in place."""
    c = LAYERS[k][3]
    obs = [add_lines(name, lines, tuple(x * 0.55 + 0.45 for x in c) if base > 1 else c, base, k, 1.0 if base > 1 else 0.6)]
    if faces:
        obs.append(add_solid(name + 'solid', faces, c, 0.2, k))
    ANIM.append((obs, tuple(at), rot, spin, bob))


D = [[] for _ in range(7)]   # supporting detail
BG = [[] for _ in range(7)]  # dim background detail
MK = [[] for _ in range(7)]  # the landmark of each layer
SF = [[] for _ in range(7)]  # faintly filled faces, so landmarks read as solid
zc = [ZTOP[k] - LAYERS[k][2] * 0.5 for k in range(7)]


def box_faces(sx, sy, sz):
    b = box(sx, sy, sz)
    lo, hi = b[0][:4], b[1][:4]
    return [lo, hi] + [np.array([lo[i], lo[(i + 1) % 4], hi[(i + 1) % 4], hi[i]]) for i in range(4)]


def tent_faces(s):
    w, l, h = s, s * 1.4, s * 0.8
    return [A((-w, -l, 0), (0, -l, h), (0, l, h), (-w, l, 0)), A((w, -l, 0), (0, -l, h), (0, l, h), (w, l, 0)), A((-w, -l, 0), (0, -l, h), (w, -l, 0))]


# 1 curiosity: the rim camp
cr = dict(at=(-3.0, 0.15, 0))
MK[0] += xf(crane(1.25, 3.0, 1.75), **cr)
SF[0] += xf([A((-.1, -.1, 0), (.1, -.1, 0), (.1, -.1, 1.25), (-.1, -.1, 1.25))], **cr)
SF[0] += xf(xf([A((-.06, -.06, 0), (.06, -.06, 0), (.06, -.06, 3.5), (-.06, -.06, 3.5))], at=(-0.5, 0, 1.25), ry=PI / 2), **cr)
for x, y, rz in ((3.3, 0.7, 0.3), (4.6, 1.6, -0.4), (-4.3, 1.0, 0.5)):
    D[0] += xf(tent(0.5), at=(x, y, 0), rz=rz)
    SF[0] += xf(tent_faces(0.5), at=(x, y, 0), rz=rz)
D[0] += [A((5.6, 0.5, 0), (5.6, 0.5, 1.7))] + [A((5.6 - w, 0.5, z), (5.6 + w, 0.5, z)) for z, w in ((1.15, 0.26), (1.38, 0.18), (1.58, 0.1))]
D[0] += [A((5.6, 0.5, 1.2), (6.3, 0.9, 0)), A((5.6, 0.5, 1.2), (5.0, 1.0, 0))]
for x, y, z in ((-3.6, 0.5, 0), (-3.95, 0.7, 0), (-3.7, 0.6, 0.3)):
    D[0] += xf(box(0.32, 0.32, 0.3), at=(x, y, z), rz=x)
    SF[0] += xf(box_faces(0.32, 0.32, 0.3), at=(x, y, z), rz=x)
for x, y in ((3.95, 0.3), (-3.25, 0.9)):
    D[0] += xf(figure(), at=(x, y, 0))
D[0] += ledge(0, 0.45, 0.2, 1.25, 0.5) + ledge(0, 0.85, 1.35, 2.85, 0.6)
D[0] += stairs(ow(0, 1.25, 0.45, 0.25), ow(0, 1.45, 0.85, 0.25), 6)
D[0] += ladder(ow(0, 0.6, 0.0, 0.05), 0.68, 0.09) + ladder(ow(0, 2.3, 0.0, 0.05), 1.27, 0.09)
dk0 = dict(at=ow(0, 2.05, 0.85, 0.3), rz=0.25)
MK[0] += xf(desk(0.55), **dk0)
SF[0] += xf(box_faces(0.55, 0.3, 0.275), **dk0)
D[0] += xf(figure(), at=ow(0, 1.7, 0.85, 0.3)) + xf(figure(), at=ow(0, 0.7, 0.45, 0.25))

# 2 delusion: a pleasant garden that makes no sense
D[1] += ledge(1, 0.38, 0.25, 1.35, 0.5, False) + ledge(1, 0.74, 1.6, 2.9, 0.55, False)
for th, ins, s in ((0.45, 0.22, 0.55), (1.05, 0.25, 0.65)):
    D[1] += xf(tree(s), at=ow(1, th, 0.38, ins))
    D[1] += xf(tree(s * 0.9), at=ow(1, th + 0.12, 0.38, ins + 0.05) - [0, 0, 0.02], rx=PI)  # and the same trees hanging underneath
D[1] += xf(tree(0.55), at=ow(1, 1.85, 0.74, 0.28)) + xf(tree(0.55), at=ow(1, 2.7, 0.74, 0.25) + [0, 0, 0.15], ry=PI / 2)
for dx in (-0.07, 0.0, 0.07):  # a waterfall running upward
    u = np.linspace(0.98, 0.05, 30)
    p = np.array([ow(1, 1.48 + dx, x, 0.06) for x in u])
    p[:, 0] += 0.015 * np.sin(u * 40 + dx * 50)
    D[1].append(p)
for u in np.arange(0.15, 0.95, 0.16):
    c = ow(1, 1.48, u, 0.1)
    D[1].append(A(c + [-0.13, 0, -0.1], c, c + [0.13, 0, -0.1]))
loop = []
for i in range(4):  # a staircase that always climbs and joins its own start
    a = A(*[(-1, -1), (1, -1), (1, 1), (-1, 1)][i], 0) * 0.7
    b = A(*[(1, -1), (1, 1), (-1, 1), (-1, -1)][i], 0) * 0.7
    for j in range(5):
        p, q = a + (b - a) * j / 5, a + (b - a) * (j + 1) / 5
        loop += [p + [0, 0, 0.0], p + [0, 0, 0.1], q + [0, 0, 0.1]]
loop.append(loop[0])
inner = [p * [0.6, 0.6, 1] for p in loop]
lp = dict(at=(-1.0, 0.55, zc[1] + 0.3), rx=-0.8, rz=0.5)
MK[1] += xf([np.array(loop), np.array(inner)] + [A(loop[i], inner[i]) for i in range(0, len(loop), 3)], **lp)
SF[1] += xf([np.array([loop[i], loop[i + 1], inner[i + 1], inner[i]]) for i in range(len(loop) - 1)], **lp)
D[1] += bridge(ow(1, 0.8, 0.38, 0.5), ow(1, 2.35, 0.38, 0.02), 0.12)  # a bridge to a blank wall
for th, u, ins in ((0.7, 0.38, 0.4), (2.25, 0.74, 0.4)):
    D[1] += xf(arch(0.3, 0.55), at=ow(1, th, u, ins), rz=th - PI / 2)
D[1] += xf(arch(0.3, 0.55), at=(0.5, 1.0, zc[1] - 0.55), rz=0.4, ry=0.5)  # a door in mid air
D[1] += xf(tent(0.38), at=ow(1, 0.95, 0.38, 0.3) - [0, 0, 0.03], rx=PI)  # the camp again, upside down
D[1] += xf(figure(), at=ow(1, 2.05, 0.74, 0.35)) + xf(figure(), at=ow(1, 0.6, 0.38, 0.3) - [0, 0, 0.03], rx=PI)
D[1] += ladder(ow(1, 3.0, 0.0, 0.08), 1.2, 0.09)

# 3 vertigo: the great drop
ISL = [(-2.0, 0.9, 0.36, 0.62), (1.9, 1.2, 0.46, 0.75), (-0.9, 1.9, 0.6, 0.5), (1.0, 0.7, 0.72, 0.45), (-2.5, 0.5, 0.66, 0.38), (2.6, 0.5, 0.3, 0.4)]
ipos = [A(x, y, ZTOP[2] - 3.0 * u) for x, y, u, r in ISL]
for p, (_, _, _, r) in zip(ipos, ISL):
    isl = xf(island(r), at=p)
    D[2] += isl
    SF[2].append(isl[0][:-1])
for i, j in ((0, 2), (2, 3), (1, 3), (0, 4), (1, 5)):
    d = ipos[j] - ipos[i]
    d /= np.linalg.norm(d)
    D[2] += bridge(ipos[i] + d * ISL[i][3] * 0.8, ipos[j] - d * ISL[j][3] * 0.8, 0.22)
D[2] += xf(figure(), at=ipos[0] + [0.15, 0, 0]) + xf(tree(0.5), at=ipos[0] - [0.2, 0, 0]) + xf(tent(0.3), at=ipos[1] + [0.1, 0, 0], rz=0.5)
D[2] += xf(figure(), at=ipos[1] - [0.35, 0, 0]) + xf(tree(0.55), at=ipos[2]) + xf(figure(), at=ipos[3]) + xf(tree(0.35), at=ipos[4]) + xf(box(0.2, 0.2, 0.2), at=ipos[5])
for th, rr, ln in ((0.25, 2.6, 1.0), (0.85, 2.7, 0.6), (2.3, 2.7, 0.9), (2.9, 2.5, 0.65)):
    BG[2] += xf(stalactite(0.2 + ln * 0.12, ln), at=(rr * math.cos(th), rr * math.sin(th), ZTOP[2] - 0.12))
for i, z in enumerate(np.arange(ZTOP[2] + 0.1, ZTOP[3] - 0.1, -0.13)):  # the one cable down the middle
    MK[2] += xf([circle(0.055, 8) * [0.6, 1, 1]], at=(0, 0, z), rx=PI / 2, rz=PI / 2 * (i % 2))
MK[2] += [circle(0.42, 20) + [0, 0, zc[2] - 0.24], circle(0.42, 20) + [0, 0, zc[2] - 0.08]]
MK[2] += [A((0.42 * math.cos(t), 0.42 * math.sin(t), zc[2] - 0.24), (0.42 * math.cos(t), 0.42 * math.sin(t), zc[2] - 0.08)) for t in np.arange(8) * PI / 4]
SF[2].append(circle(0.42, 20)[:-1] + [0, 0, zc[2] - 0.24])
for _ in range(40):  # tiny lights far below
    t, rr = rng.uniform(0, PI), rng.uniform(0.3, 2.3)
    p = A(rr * math.cos(t), rr * math.sin(t), ZTOP[2] - 3.0 * rng.uniform(0.82, 0.97))
    BG[2] += [A(p - [0.03, 0, 0], p + [0.03, 0, 0]), A(p - [0, 0, 0.03], p + [0, 0, 0.03])]

# 4 obsession: the archive
us4 = np.linspace(0, 1, 30)
for i in range(29):  # every shelf is full
    for th in rng.uniform(0.03, PI - 0.03, 22):
        BG[3].append(A(ow(3, th, us4[i + 1], 0.02), ow(3, th, us4[i + 1] - rng.uniform(0.5, 0.95) / 29, 0.02)))
tt = np.linspace(0, 1, 400)
hel = np.stack([1.2 * np.cos(tt * 7 * PI), 1.2 * np.abs(np.sin(tt * 7 * PI)), ZTOP[3] - 1.9 * tt], -1)  # stair going round the same shelves
BG[3] += [hel, hel * [0.86, 0.86, 1]] + [A(hel[i], hel[i] * [0.86, 0.86, 1]) for i in range(0, 400, 5)]
dk = A(0.15, 0.2, zc[3] - 0.38)
MK[3] += [circle(0.5, 20) + [0, 0, dk[2]]] + xf(desk(0.5), at=dk) + xf(figure(), at=dk + [-0.4, 0, 0])
SF[3] += xf(box_faces(0.5, 0.275, 0.25), at=dk) + [circle(0.5, 20)[:-1] + [0, 0, dk[2]]]
pins = [ow(3, rng.uniform(0.1, PI - 0.1), rng.uniform(0.05, 0.95), 0.03) for _ in range(22)]
for i, p in enumerate(pins):  # notes joined by string
    D[3].append(A(p, pins[(i * 7 + 3) % 22]))
    if i % 3 == 0:
        D[3].append(A(p, dk + [0, 0, 0.45]))
for th, u in ((0.5, 0.2), (1.2, 0.35), (2.0, 0.15), (2.6, 0.5), (0.9, 0.7), (2.2, 0.8)):
    D[3].append(np.array([ow(3, th + a, u + b, 0.04) for a, b in ((0, 0), (0.3, 0), (0.3, 0.12), (0, 0.12), (0, 0))]))

# 5 mania: the engine
for x, y, dz, rr, n, w in ((-0.8, 1.25, 0.3, 0.8, 14, 1.1), (0.5, 1.35, -0.55, 0.62, 11, -1.4)):
    moving(f'gear{n}', gear(rr, n), None, 4, (x, y, zc[4] + dz), (0, 0.3, 0), (0, w, 0), base=0.3)
moving('die', die(1.0), xf(box_faces(1.0, 1.0, 1.0), at=(0, 0, -0.5)), 4, (0.85, 0.25, zc[4] + 0.12), (0.5, 0.35, 0.6), (0.55, 0.8, 0.3))
tips = []
for _ in range(12):  # crystals bursting from the walls
    th, u = rng.uniform(0.1, PI - 0.1), rng.uniform(0.08, 0.92)
    base = [ow(4, th + a, u + b, 0.05) for a, b in ((-0.09, 0), (0.09, 0), (0, 0.09), (-0.09, 0))]
    tip = ow(4, th + rng.uniform(-0.2, 0.2), u + rng.uniform(-0.1, 0.1), rng.uniform(0.4, 0.8))
    tips.append(tip)
    BG[4] += [np.array(base)] + [A(b, tip) for b in base[:3]]
for i in range(4):  # lightning between them
    a, b = tips[i], tips[(i * 5 + 7) % 12]
    t = np.linspace(0, 1, 9)[:, None]
    p = a + (b - a) * t
    p[1:-1] += rng.normal(0, 0.09, (7, 3))
    D[4].append(p)
for i in range(18):  # paper caught in the storm
    t = i / 18
    c = A(1.3 * (1 - 0.5 * t) * math.cos(t * 13), 0.2 + 0.9 * abs(math.sin(t * 13)), ZTOP[4] - 2.0 * (0.05 + 0.9 * t))
    D[4] += xf([A((-0.08, 0, -0.11), (0.08, 0, -0.11), (0.08, 0, 0.11), (-0.08, 0, 0.11), (-0.08, 0, -0.11))], at=c, rz=rng.uniform(0, 6), rx=rng.uniform(0, 6))
for x in (-1.5, -0.2, 1.45):  # numbers streaming up the walls
    y = math.sqrt(max(0.1, 1.7 ** 2 - x * x)) - 0.05
    for j in range(11):
        BG[4] += xf(digit(int(rng.integers(0, 10)), 0.06), at=(x, y, ZTOP[4] - 0.15 - j * 0.17))

# 6 oblivion: the drowned dark
zl = ZTOP[5] - 1.8 * 0.62
lake = [np.array([ow(5, t, 0.62) for t in TH])]
for rr in (0.35, 0.7, 1.05, 1.4):
    lake += broken([circle(rr, 40, 0.05, PI - 0.05) + [0, 0, zl]], 0.5, 3, 8)
ruins = xf(crane(1.25, 1.6, 0.5), at=(-0.75, 0.55, zl - 0.55), ry=-0.45, rz=0.3)
ruins += xf(gear(0.5, 10), at=(0.95, 0.75, zl - 0.05), ry=0.4)
shelf = [A((-0.3, 0, z), (0.3, 0, z)) for z in np.arange(0, 0.85, 0.16)] + [A((x, 0, 0), (x, 0, 0.8)) for x in (-0.3, 0, 0.3)]
ruins += xf(shelf, at=(0.25, 1.2, zl - 0.25), ry=0.35, rz=-0.3)
D[5] += clip(ruins, zl)
D[5] += ledge(5, 0.28, 2.0, 2.9, 0.45, False) + xf(tent(0.36), at=ow(5, 2.45, 0.28, 0.25), rz=1.0)
D[5] += [np.array(stairs(ow(5, 2.0, 0.28, 0.3), ow(5, 1.3, 0.5, 0.5), 9)[0][:11])]  # a stair that just stops
D[5] = broken(D[5], 0.8, 5, 12)
MK[5] += lake

# 7 transcendence: the other side
PGC = A(0, 0.25, ZTOP[6] - 2.05)
pg = [A((-0.5, 0, -0.7), (0.5, 0, -0.7), (0.5, 0, 0.7), (-0.5, 0, 0.7), (-0.5, 0, -0.7)), A((-0.36, 0, 0.5), (0.2, 0, 0.5)), A((-0.36, 0, 0.46), (0.2, 0, 0.46))]
pg += [A((-0.36, 0, z), (-0.36 + w, 0, z)) for z, w in zip(np.arange(0.3, -0.56, -0.1), (0.72, 0.66, 0.72, 0.5, 0.72, 0.7, 0.6, 0.72, 0.35))]
moving('page', xf(pg, s=1.4), xf([pg[0][:4]], s=1.4) * 2, 6, PGC, (0, 0, 0.3), (0, 0, -0.1), 0.06)
for rr in (1.6, 2.0):
    D[6] += xf([circle(rr, 60)], at=PGC, rx=PI / 2)
for rr in (4.5, 6.5, 9.0, 12.0):  # a horizon on the far side
    BG[6] += [circle(rr, 90, 0, PI) + [0, 0, ZTOP[6] - 3.6]]
for i in range(24):
    t = 2 * PI * (i + 0.5) / 24
    for rr in (2.6, 3.4):
        p = PGC + [rr * math.cos(t), 0, rr * math.sin(t)]
        BG[6] += [A(p - [0.05, 0, 0], p + [0.05, 0, 0]), A(p - [0, 0, 0.05], p + [0, 0, 0.05])]

for k in range(7):
    c = LAYERS[k][3]
    add_lines(f'L{k + 1}bg', BG[k], c, 0.28, k, 0.5)
    add_lines(f'L{k + 1}detail', D[k], tuple(x * 0.85 + 0.15 for x in c), 0.75, k, 0.7)
    add_lines(f'L{k + 1}mark', MK[k], tuple(x * 0.55 + 0.45 for x in c), 1.5, k, 1.0)
    if SF[k]:
        add_solid(f'L{k + 1}solid', SF[k], c, 0.2, k)

# the ground around it: strata on the cut face, and the surface behind
XS = np.linspace(0, 1, 90)
for k in range(6):
    colr = LAYERS[k][3]
    for j in range(3):
        f = j / 3
        z0 = ZTOP[k] - LAYERS[k][2] * f
        lines = []
        for sgn in (-1, 1):
            x0 = radius(k, 0.0 if sgn > 0 else PI, f) + (0.0 if j == 0 else 0.25)
            x = sgn * (x0 + (16 - x0) * XS)
            z = z0 + (0.1 * np.sin(0.8 * x + 2 * k + j) + 0.05 * np.sin(2.1 * x + k)) * np.minimum(1, (np.abs(x) - x0) * 2)
            lines.append(np.stack([x, np.zeros_like(x), z], -1))
        if k == 5:
            lines = broken(lines, 0.35, 3, 8, 0.04)
        add_lines(f'strata{k}_{j}', lines, colr, 0.3 if j == 0 else 0.07, k, 1.2 if j == 0 else 0.7)

surf = []
gx = np.linspace(-16, 16, 161)
for y in np.arange(0.8, 9.0, 0.8):
    keep = np.hypot(gx, y) > 2.35
    for part in (gx[(gx < 0) & keep], gx[(gx > 0) & keep]):
        surf.append(np.stack([part, np.full_like(part, y), 0.06 * np.sin(part * 0.9 + y)], -1))
for x in np.arange(-16, 16.1, 1.0):
    y0 = math.sqrt(max(0.0, 2.35 ** 2 - x * x))
    ys = np.linspace(y0, 8.8, 30)
    surf.append(np.stack([np.full_like(ys, x), ys, 0.06 * np.sin(x * 0.9 + ys)], -1))
add_lines('surface', surf, LAYERS[0][3], 0.1, None, 0.7)

# where we are
bm = bmesh.new()
bmesh.ops.create_icosphere(bm, subdivisions=0, radius=1.0)
bmesh.ops.scale(bm, vec=(0.7, 0.7, 1.2), verts=bm.verts)
me = bpy.data.meshes.new('marker')
bm.to_mesh(me)
bm.free()
me.materials.append(additive_mat('marker', 14.0))
marker = add_obj('marker', me)
marker.color = (0.75, 1.0, 0.85, 1.0)
t = np.linspace(0, 2 * PI, 49)
halo = add_lines('halo', [np.stack([np.cos(t), np.sin(t), 0 * t], -1) * 2.2, np.stack([np.cos(t), np.sin(t), 0 * t], -1) * 3.2], (0.75, 1.0, 0.85), 1.0, None, 0.8)
OBJS.pop()
trail_cu = bpy.data.curves.new('trail', 'CURVE')
trail_cu.dimensions = '3D'
trail_cu.bevel_resolution = 0
trail_cu.materials.append(MAT_LINE)
trail = add_obj('trail', trail_cu)
trail.color = (0.7, 1.0, 0.8, 0.9)

cam = add_obj('cam', bpy.data.cameras.new('cam'))
cam.data.sensor_fit = 'VERTICAL'
cam.data.angle = math.radians(38)
scene.camera = cam

# ---------------------------------------------------------------- render
r = scene.render
r.engine = 'CYCLES'
r.resolution_x, r.resolution_y, r.resolution_percentage = 1920, 1080, args.scale
r.fps = FPS
r.use_motion_blur = True
r.motion_blur_shutter = 0.4
r.use_persistent_data = True
r.image_settings.file_format = 'OPEN_EXR'
r.image_settings.color_depth = '16'
r.image_settings.exr_codec = 'ZIP'
cy = scene.cycles
cy.device = 'CPU'
cy.samples = args.samples
cy.use_adaptive_sampling = False
cy.use_denoising = True
cy.max_bounces = 1
cy.transparent_max_bounces = 48
W, H = 1920 * args.scale // 100, 1080 * args.scale // 100


def smooth(a, b, x):
    u = min(1.0, max(0.0, (x - a) / (b - a)))
    return u * u * (3 - 2 * u)


def framing(k):
    """Where the camera ends up for the card of layer k: target, offset direction, distance."""
    h = LAYERS[k][2]
    rr = float(radius(k, 0.0, 0.5)) if k < 6 else 2.4
    d = max(2.1 * h, 3.1 * rr)
    fw = 2 * d * math.tan(math.radians(19)) * 16 / 9
    target = Vector((-0.27 * fw, 0, ZTOP[k] - h * 0.5 + (0.3 if k == 0 else -0.14 * h)))
    if k == 2:
        target.z -= 0.12 * h
    if k == 6:  # look up at the page
        target.z = ZTOP[6] - 1.75
    off = {2: (-0.1, -0.8, 0.6), 6: (-0.06, -1.0, -0.14)}.get(k, (-0.12, -1.0, 0.2))
    return target, Vector(off), d


def pose(k, f):
    """Set everything for frame f of the card for layer k."""
    t = f / FPS
    h = LAYERS[k][2]
    zc = ZTOP[k] - h * (0.5 if k < 6 else 0.3)
    target, off, d = framing(k)
    e = smooth(0.0, 1.8, t)
    d = d * (1.5 - 0.5 * e) * (1 - 0.035 * smooth(1.6, DUR, t))  # push in, then a slow drift
    target = target + Vector((0, 0, 0.6 * h * (1 - e)))
    cam.location = target + off * d
    cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()
    flick = 0.75 + 0.25 * math.sin(f * 2.3) if t < 0.5 else 1.0
    for ob, layer, base, thick in OBJS:
        ob.hide_render = not (layer == k or layer == k + 1 or (layer is None and k == 0))
        mult = 1.5 * smooth(0.0, 0.45, t) * flick if layer == k else smooth(0.3, 1.0, t)
        ob.color[3] = base * mult
        if thick is not None:
            ob.data.bevel_depth = 0.0011 * d * thick
    for obs, loc, rot0, spin, bob in ANIM:
        for ob in obs:
            ob.rotation_euler = tuple(rot0[i] + spin[i] * t for i in range(3))
            ob.location = (loc[0], loc[1], loc[2] + bob * math.sin(t * 1.6))
    u = min(1.0, t / 1.4)
    zm = zc + (0.75 * h + 0.5) * (1 - u) ** 3  # the marker drops in from the layer above
    s = 0.012 * d * (1 + 0.08 * math.sin(t * 8))
    marker.location = (0, 0, zm)
    marker.scale = (s, s, s)
    marker.rotation_euler = (0, 0, t * 2.0)
    halo.location, halo.scale = marker.location, marker.scale
    halo.data.bevel_depth = 0.0011 * d / s
    trail_cu.splines.clear()
    z = ZTOP[k] + 2.5
    while z > zm + 3.5 * s:  # dashed path already travelled
        sp = trail_cu.splines.new('POLY')
        sp.points.add(1)
        sp.points[0].co = (0, 0, z, 1)
        sp.points[1].co = (0, 0, max(z - 0.014 * d, zm + 3.5 * s), 1)
        z -= 0.024 * d
    trail_cu.bevel_depth = 0.0012 * d
    for ob in (marker, halo, trail, cam):
        ob.keyframe_insert('location', frame=f)
        ob.keyframe_insert('rotation_euler', frame=f)
    bpy.context.view_layer.update()


def load(path):
    im = bpy.data.images.load(path)
    w, h = im.size
    px = np.empty(w * h * 4, dtype=np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    return np.ascontiguousarray(px.reshape(h, w, 4)[::-1, :, :3])  # RGB, top row first


# ---------------------------------------------------------------- type and grade
def font(name, px):
    return ImageFont.truetype(os.path.join(HERE, 'fonts', name), max(6, int(px)))


def text_layer(items):
    """items: (x, y, text, font, tracking px, colour, gain). Returns linear RGB light."""
    out = np.zeros((H, W, 3), np.float32)
    for x, y, text, fnt, track, colr, gain in items:
        if gain <= 0 or not text:
            continue
        mask = Image.new('L', (W, H), 0)
        dr = ImageDraw.Draw(mask)
        for ch in text:
            dr.text((x, y), ch, font=fnt, fill=255)
            x += fnt.getlength(ch) + track
        out += (np.asarray(mask, np.float32) / 255.0)[:, :, None] * np.array(colr, np.float32) * gain
    return out


def text_width(text, fnt, track):
    return sum(fnt.getlength(ch) + track for ch in text) - track


def pale(c, a):
    return tuple(x * (1 - a) + a for x in c)


YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)
VIGNETTE = (1 - 0.55 * np.sqrt(((XX / W - 0.5) * 1.2) ** 2 + ((YY / H - 0.5) * 1.2) ** 2) ** 2.2)[:, :, None]
SCAN = (1 - 0.1 * (YY.astype(np.int32) % 3 == 0))[:, :, None]


def grade(img, glitch, seed):
    k = H / 1080.0
    small = cv2.resize(img, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    bright = np.maximum(small - 0.5, 0)
    bloom = np.zeros_like(small)
    for sigma, gain in ((2.5, 0.22), (8, 0.14), (26, 0.09)):
        bloom += cv2.GaussianBlur(bright, (0, 0), sigma * k) * gain
    haze = cv2.GaussianBlur(small, (0, 0), 40 * k) * 0.05
    img = img + cv2.resize(bloom + haze, (W, H), interpolation=cv2.INTER_LINEAR)
    g = np.random.default_rng(seed)
    if glitch > 0.01:  # horizontal tearing
        for b in range(40):
            if g.random() < 0.06 + 0.3 * glitch:
                y0, y1 = b * H // 40, (b + 1) * H // 40
                img[y0:y1] = np.roll(img[y0:y1], int((g.random() - 0.5) * 0.09 * glitch * W), axis=1)
    ca = 0.0012 + 0.005 * glitch
    out = img.copy()
    for ch, s in ((0, 1 + ca), (2, 1 - ca)):
        mat = np.array([[s, 0, (1 - s) * W / 2], [0, s, (1 - s) * H / 2]], dtype=np.float32)
        out[:, :, ch] = cv2.warpAffine(img[:, :, ch], mat, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    img = out * VIGNETTE * SCAN
    img = 1 - np.exp(-img * 1.15)
    lum = img.max(axis=2, keepdims=True)
    img = img + (lum - img) * (lum ** 8) * 0.35
    img = np.power(np.clip(img, 0, 1), 1 / 2.2)
    img = img + (g.random((H, W, 1), dtype=np.float32) - 0.5) * (0.02 + 0.04 * glitch)
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def compose(k, f, img):
    """Soften the next layer, add the type, grade. Returns uint8 RGB."""
    name, sub, h, colr, glitch = LAYERS[k]
    t = f / FPS
    if k < 6:  # the next layer down sits out of focus
        yb = (1 - world_to_camera_view(scene, cam, Vector((0, 0, ZTOP[k + 1]))).y) * H
        m = np.clip((YY - (yb - 0.03 * H)) / (0.09 * H), 0, 1)[:, :, None]
        img = img * (1 - m) + cv2.GaussianBlur(img, (0, 0), H * 0.014) * m * 0.85
    on = smooth(1.35, 1.8, t)
    img = img * (1 - on * (0.88 - 0.88 * np.clip((XX / W - 0.3) / 0.25, 0, 1) ** 1.5))[:, :, None]  # quiet the left side for the type
    x0 = W * 0.075
    size = H * 0.15
    f_title = font('Orbitron-Black.otf', size)
    wmax = W * 0.42
    tw = text_width(name, f_title, size * 0.04)
    if tw > wmax:
        size *= wmax / tw
        f_title = font('Orbitron-Black.otf', size)
        tw = wmax
    y_title = H * 0.47 - size * 0.6
    f_small = font('Orbitron-Medium.otf', H * 0.034)
    f_sub = font('Orbitron-Medium.otf', H * 0.04)
    bright = 0.6 if k == 5 else 1.0
    n_title = int(np.clip((t - 1.65) / 0.22, 0, 1) * len(name) + 0.999) if t > 1.65 else 0
    n_sub = int(np.clip((t - 2.15) * 34, 0, len(sub)))
    hit = 1 + 1.6 * math.exp(-max(0.0, t - 1.87) * 7) if t > 1.65 else 0
    items = [
        (x0, y_title - H * 0.075, f'LAYER {k + 1:02d}', f_small, H * 0.012, pale(colr, 0.45), 0.9 * bright * smooth(1.45, 1.6, t) * (0.6 + 0.4 * (f % 2) if t < 1.7 else 1)),
        (x0, y_title, name[:n_title], f_title, size * 0.04, pale(colr, 0.3), 1.7 * bright * hit),
        (x0, y_title + size * 1.42, sub[:n_sub], f_sub, H * 0.004, pale(colr, 0.55), 0.8 * bright),
    ]
    txt = text_layer(items)
    y_bar = int(y_title + size * 1.22)
    bar = int(tw * smooth(1.85, 2.15, t))
    txt[y_bar:y_bar + max(2, H // 300), int(x0):int(x0) + bar] += np.array(pale(colr, 0.3), np.float32) * 1.2 * bright
    if k == 4:  # the type starts to double
        g = np.random.default_rng(f // 2)
        txt = txt + 0.35 * np.roll(txt, (int(H * 0.008 * g.uniform(0.3, 1.6)), int(W * 0.012 * g.uniform(-1.5, 1.5))), axis=(0, 1))
    if k == 5:  # and then starts to go missing
        g = np.random.default_rng(105)
        for _ in range(int(80 * smooth(2.3, 3.5, t))):
            bw, bh = int(g.uniform(0.01, 0.07) * W), int(g.uniform(0.004, 0.03) * H)
            bx, by = int(g.uniform(0, 0.6) * W), int(g.uniform(0.3, 0.7) * H)
            txt[by:by + bh, bx:bx + bw] *= g.choice([0.0, 0.0, 0.25])
    burst = math.exp(-abs(t - 1.75) * 9) + smooth(DUR - 0.3, DUR - 0.05, t)
    fade = smooth(0.0, 0.2, t) * (1 - smooth(DUR - 0.22, DUR, t))
    wob = 0.6 + 0.4 * math.sin(f * 1.7) * math.sin(f * 0.31)
    return grade((img + txt) * fade, glitch * wob + 0.5 * burst, 1000 * k + f)


cards = [int(x) - 1 for x in args.cards.split(',')]
frames = [int(x) for x in args.frames.split(',')] if args.frames else list(range(NF))
os.makedirs(os.path.join(HERE, 'out'), exist_ok=True)
for k in cards:
    exr = os.path.join(HERE, 'out', 'exr', f'card{k + 1}')
    os.makedirs(exr, exist_ok=True)
    for f in frames:  # render what is missing
        path = os.path.join(exr, f'f{f:04d}.exr')
        if os.path.exists(path) and not args.force:
            continue
        for g in (f - 1, f + 1, f):  # neighbours first, for motion blur
            pose(k, g)
        scene.frame_set(f)
        pose(k, f)
        r.filepath = path
        bpy.ops.render.render(write_still=True)
        print(f'[cards] card {k + 1} frame {f} rendered', flush=True)
    if args.render_only:
        continue
    slug = f'layer{k + 1}_{LAYERS[k][0].lower()}'
    if args.frames:  # stills for checking
        os.makedirs(os.path.join(HERE, 'out', 'stills'), exist_ok=True)
        for f in frames:
            pose(k, f)
            img = compose(k, f, load(os.path.join(exr, f'f{f:04d}.exr')))
            cv2.imwrite(os.path.join(HERE, 'out', 'stills', f'{slug}_f{f:04d}.png'), img[:, :, ::-1])
        continue
    cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
           '-vf', 'crop=trunc(iw/2)*2:trunc(ih/2)*2', '-c:v', 'libx264', '-preset', 'slow', '-crf', '17', '-pix_fmt', 'yuv420p',
           '-movflags', '+faststart', os.path.join(HERE, 'out', slug + ('' if args.scale == 100 else f'_{H}p') + '.mp4')]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in frames:
        pose(k, f)
        ff.stdin.write(compose(k, f, load(os.path.join(exr, f'f{f:04d}.exr'))).tobytes())
    ff.stdin.close()
    ff.wait()
    print(f'[cards] wrote {slug}', flush=True)
