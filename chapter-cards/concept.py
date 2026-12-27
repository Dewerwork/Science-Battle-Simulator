"""Concept stills for the "seven layers of madness" chapter cards (Blender, Cycles).

    python concept.py                 every still: wide map plus a card per layer
    python concept.py --only wide3,card5
    python concept.py --scale 50      quicker, smaller

Writes PNGs to concept/. Needs: pip install bpy opencv-python-headless pillow
"""
import argparse
import math
import os
import sys
import tempfile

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
ap.add_argument('--only', default='')
ap.add_argument('--scale', type=int, default=67)
ap.add_argument('--samples', type=int, default=32)
args = ap.parse_args(argv)

rng = np.random.default_rng(7)
PI = math.pi
NT = 61  # points along each half ring

# name, subtitle, height, colour (linear), glitch amount on the card
LAYERS = [
    ('CURIOSITY', '"Just a quick look"', 1.5, (0.03, 1.0, 0.2), 0.0),
    ('DELUSION', '"I can stop anytime"', 1.7, (0.22, 1.0, 0.1), 0.04),
    ('VERTIGO', '"How deep does this go?"', 3.0, (0.6, 1.0, 0.06), 0.12),
    ('OBSESSION', '"It all connects"', 1.9, (1.0, 0.62, 0.03), 0.08),
    ('MANIA', '"The numbers are talking"', 2.0, (1.0, 0.16, 0.03), 0.22),
    ('OBLIVION', '"..."', 1.8, (0.42, 0.1, 0.1), 0.5),
    ('TRANSCENDENCE', '"One page more"', 2.4, (1.0, 0.82, 0.5), 0.0),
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
        return 1.9 + 1.7 * np.sin(PI * u ** 0.8) ** 0.8
    if k == 3:
        return 1.15 + 0.07 * np.sin(44 * u)
    if k == 4:
        return 1.9 + 0.3 * np.sin(7 * th + 9 * u) + 0.55 * np.sin(23 * th + 31 * u) * np.sin(17 * u + 5 * th)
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
RINGS = [7, 8, 7, 30, 10, 9, 9]
VERTS = [25, 21, 41, 9, 19, 17, 25]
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
        for _ in range(160):  # the scan falling apart
            p = np.array([rng.uniform(-4.5, 4.5), rng.uniform(0, 2.5), rng.uniform(ZTOP[6] - 0.3, ZTOP[5] + 0.4)])
            d = rng.normal(0, 1, 3)
            dust.append(np.array([p, p + d / np.linalg.norm(d) * rng.uniform(0.05, 0.22)]))
        add_lines('L6dust', dust, colr, 0.5, k)
    add_lines(f'L{k + 1}rings', rings, colr, 0.55, k)
    add_lines(f'L{k + 1}verts', verts, colr, 0.3, k, 0.8)
    add_lines(f'L{k + 1}edges', edges, colr, 1.2, k, 1.5)

    if k == 3:  # a tight coil that goes round and round
        t = np.linspace(0, 1, 500)
        add_lines('L4coil', [np.stack([0.55 * np.cos(t * 60), 0.55 * np.sin(t * 60), ZTOP[3] - h * t], -1)], colr, 0.5, k)
    if k == 6:  # the bottom opens into light
        rays = []
        for th in np.linspace(0, PI, 21):
            for el in (0.25, 0.6, 1.0, 1.35):
                d = np.array([math.cos(th) * math.sin(el), math.sin(th) * math.sin(el), -math.cos(el)])
                rays.append(np.array([[0, 0, ZTOP[6] - 0.15] + d * 0.5, [0, 0, ZTOP[6] - 0.15] + d * 7.0]))
        add_lines('L7rays', rays, colr, 0.22, k, 0.7)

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
        ob.color = (*colr, 0.5)
        OBJS.append((ob, k, 0.5, None))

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
r.image_settings.file_format = 'OPEN_EXR'
r.image_settings.color_depth = '16'
cy = scene.cycles
cy.device = 'CPU'
cy.samples = args.samples
cy.use_denoising = True
cy.max_bounces = 2
cy.transparent_max_bounces = 64
W, H = 1920 * args.scale // 100, 1080 * args.scale // 100


def setup(k, mode):
    """Aim the camera and light the layers for layer k. Returns the camera distance."""
    h = LAYERS[k][2]
    zc = ZTOP[k] - h * (0.5 if k < 6 else 0.3)
    if mode == 'wide':
        target, d = Vector((1.5, 0, -6.9)), 27.0
        cam.location = target + Vector((-3.0, -d, 3.2))
    else:
        rr = float(radius(k, 0.0, 0.5)) if k < 6 else 2.4
        d = 2.8 * max(h, 1.25 * rr)
        fw = 2 * d * math.tan(math.radians(19)) * 16 / 9
        target = Vector((-0.245 * fw, 0, zc))
        cam.location = target + Vector((-0.12 * d, -d, 0.2 * d))
    cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()
    for ob, layer, base, thick in OBJS:
        if mode == 'wide':
            mult = 1.0 if layer is None else (1.7 if layer == k else (0.8 if layer < k else 0.45))
        else:
            mult = 1.0 if layer is None else (1.5 if layer == k else 0.4)
        ob.color[3] = base * mult
        if thick is not None:
            ob.data.bevel_depth = 0.0011 * d * thick
    s = 0.012 * d
    marker.location = (0, 0, zc)
    marker.scale = (s, s, s)
    halo.location, halo.scale = marker.location, marker.scale
    halo.data.bevel_depth = 0.0011 * d / s
    trail_cu.splines.clear()
    z = 1.2
    while z > zc + 3.5 * s:  # dashed path already travelled
        sp = trail_cu.splines.new('POLY')
        sp.points.add(1)
        sp.points[0].co = (0, 0, z, 1)
        sp.points[1].co = (0, 0, max(z - 0.014 * d, zc + 3.5 * s), 1)
        z -= 0.024 * d
    trail_cu.bevel_depth = 0.0012 * d
    bpy.context.view_layer.update()
    return d


def render():
    path = os.path.join(tempfile.gettempdir(), 'pit_concept.exr')
    r.filepath = path
    bpy.ops.render.render(write_still=True)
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
            if g.random() < 0.1 + 0.3 * glitch:
                y0, y1 = b * H // 40, (b + 1) * H // 40
                img[y0:y1] = np.roll(img[y0:y1], int((g.random() - 0.5) * 0.09 * glitch * W), axis=1)
    ca = 0.0012 + 0.005 * glitch
    out = img.copy()
    for ch, s in ((0, 1 + ca), (2, 1 - ca)):
        mat = np.array([[s, 0, (1 - s) * W / 2], [0, s, (1 - s) * H / 2]], dtype=np.float32)
        out[:, :, ch] = cv2.warpAffine(img[:, :, ch], mat, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    img = out
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rr = np.sqrt(((xx / W - 0.5) * 1.2) ** 2 + ((yy / H - 0.5) * 1.2) ** 2)
    img = img * (1 - 0.55 * rr ** 2.2)[:, :, None]
    img = img * (1 - 0.1 * (yy.astype(np.int32) % 3 == 0))[:, :, None]  # scan lines
    img = 1 - np.exp(-img * 1.15)
    lum = img.max(axis=2, keepdims=True)
    img = img + (lum - img) * (lum ** 8) * 0.35
    img = np.power(np.clip(img, 0, 1), 1 / 2.2)
    img = img + (g.random((H, W, 1), dtype=np.float32) - 0.5) * (0.02 + 0.05 * glitch)
    return (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)


def save(name, img):
    os.makedirs(os.path.join(HERE, 'concept'), exist_ok=True)
    cv2.imwrite(os.path.join(HERE, 'concept', name + '.png'), img[:, :, ::-1])
    print('[concept] wrote', name, flush=True)


def shot_wide(k):
    setup(k, 'wide')
    img = render()
    items = []
    f_num, f_name = font('Orbitron-Black.otf', H * 0.026), font('Orbitron-Medium.otf', H * 0.026)
    for j, L in enumerate(LAYERS):
        x_edge = float(radius(j, 0.0, 0.5)) if j < 6 else 2.0
        p = world_to_camera_view(scene, cam, Vector((x_edge + 0.7, 0, ZTOP[j] - L[2] * 0.5)))
        x, y = max(p.x * W, 0.6 * W), (1 - p.y) * H - H * 0.016
        gain = 1.5 if j == k else (0.55 if j < k else 0.3)
        colr = pale(L[3], 0.35)
        items.append((x, y, f'{j + 1:02d}', f_num, 2, colr, gain))
        items.append((x + H * 0.06, y, L[0], f_name, 3, colr, gain))
    items.append((W * 0.04, H * 0.88, 'DESCENT MAP', font('Orbitron-Medium.otf', H * 0.022), 6, pale(LAYERS[0][3], 0.3), 0.6))
    items.append((W * 0.04, H * 0.92, f'CURRENT POSITION  //  LAYER {k + 1:02d}', font('Orbitron-Medium.otf', H * 0.016), 4, pale(LAYERS[k][3], 0.3), 0.5))
    save(f'wide{k + 1}', grade(img + text_layer(items), 0.3 * LAYERS[k][4], k))


def shot_card(k):
    name, sub, h, colr, glitch = LAYERS[k]
    setup(k, 'card')
    img = render()
    xx = np.linspace(0, 1, W, dtype=np.float32)[None, :, None]
    img = img * (0.12 + 0.88 * np.clip((xx - 0.3) / 0.25, 0, 1) ** 1.5)  # quiet the left side for the type
    x0 = W * 0.075
    size = H * 0.15
    f_title = font('Orbitron-Black.otf', size)
    wmax = W * 0.42
    tw = text_width(name, f_title, size * 0.04)
    if tw > wmax:
        size *= wmax / tw
        f_title = font('Orbitron-Black.otf', size)
    y_title = H * 0.47 - size * 0.6
    f_small = font('Orbitron-Medium.otf', H * 0.034)
    f_sub = font('Orbitron-Medium.otf', H * 0.04)
    bright = 0.55 if k == 5 else 1.0
    items = [
        (x0, y_title - H * 0.075, f'LAYER {k + 1:02d}', f_small, H * 0.012, pale(colr, 0.45), 0.9 * bright),
        (x0, y_title, name, f_title, size * 0.04, pale(colr, 0.3), 1.7 * bright),
        (x0, y_title + size * 1.42, sub, f_sub, H * 0.004, pale(colr, 0.55), 0.8 * bright),
    ]
    txt = text_layer(items)
    y_bar = int(y_title + size * 1.22)
    txt[y_bar:y_bar + max(2, H // 300), int(x0):int(x0 + min(tw, wmax))] += np.array(pale(colr, 0.3), np.float32) * 1.2 * bright
    g = np.random.default_rng(100 + k)
    if k == 4:  # the type starts to double
        txt = txt + 0.35 * np.roll(txt, (int(H * 0.008), int(W * 0.012)), axis=(0, 1))
    if k == 5:  # and then starts to go missing
        for _ in range(70):
            bw, bh = int(g.uniform(0.01, 0.07) * W), int(g.uniform(0.004, 0.03) * H)
            bx, by = int(g.uniform(0, 0.6) * W), int(g.uniform(0.3, 0.7) * H)
            txt[by:by + bh, bx:bx + bw] *= g.choice([0.0, 0.0, 0.25])
    save(f'card{k + 1}', grade(img + txt, glitch, 50 + k))


shots = [s for s in args.only.split(',') if s] or ['wide1', 'wide3'] + [f'card{i}' for i in range(1, 8)]
for s in shots:
    (shot_wide if s.startswith('wide') else shot_card)(int(s[-1]) - 1)
