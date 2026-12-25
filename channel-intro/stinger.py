"""Hologram war table stinger with a missile strike, built and rendered with Blender (Cycles).

    python stinger.py                     render every frame to out/exr/
    python stinger.py --frames 10,45,70   render only these frames
    python stinger.py --scale 50 --samples 16   quick preview quality
    python stinger.py --save scene.blend  also save a .blend to open in Blender

Needs the `bpy` package (pip install bpy) or run it inside Blender:
    blender -b -P stinger.py -- --frames 70
Then run post.py to grade the frames and encode the mp4.
"""
import argparse
import json
import math
import os
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30
DURATION = 5.0
NF = int(FPS * DURATION)
T_CHARGE, T_CLASH, T_LOCK = 0.85, 2.5, 3.05  # T_CLASH is the missile impact
GREEN = (0.03, 1.0, 0.2)
PALE = (0.3, 1.0, 0.6)
TEXT_Z = 1.95
TEXT_W = 9.2

argv = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument('--frames', default='')
ap.add_argument('--scale', type=int, default=100)
ap.add_argument('--samples', type=int, default=40)
ap.add_argument('--save', default='')
ap.add_argument('--out', default=os.path.join(HERE, 'out', 'exr'))
args = ap.parse_args(argv)

with open(os.path.join(HERE, 'config.json')) as fh:
    CFG = json.load(fh)

rng = np.random.default_rng(1337)
clamp01 = lambda x: np.clip(x, 0.0, 1.0)


def smooth(a, b, x):
    u = clamp01((x - a) / (b - a))
    return u * u * (3 - 2 * u)


def ease_out(u):
    return 1 - (1 - clamp01(u)) ** 3


def ease_in_out(u):
    u = clamp01(u)
    return np.where(u < 0.5, 4 * u ** 3, 1 - (-2 * u + 2) ** 3 / 2)


def hash01(a, b):
    s = math.sin(a * 127.1 + b * 311.7) * 43758.5453
    return s - math.floor(s)


# ---------------------------------------------------------------- scene
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 0, NF - 1
scene.render.fps = FPS
col = scene.collection


def add_obj(name, data):
    ob = bpy.data.objects.new(name, data)
    col.objects.link(ob)
    return ob


# ---------------------------------------------------------------- materials
VAL = {}  # named Value nodes that are driven per frame


def new_mat(name):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    return mat, nt, out


def value(nt, key, v=0.0):
    n = nt.nodes.new('ShaderNodeValue')
    n.outputs[0].default_value = v
    VAL.setdefault(key, []).append(n)
    return n.outputs[0]


def setv(key, v):
    for n in VAL[key]:
        n.outputs[0].default_value = float(v)


def m(nt, op, a, b=None, c=None, clamp=False):
    n = nt.nodes.new('ShaderNodeMath')
    n.operation = op
    n.use_clamp = clamp
    for i, x in enumerate((a, b, c)):
        if x is None:
            continue
        if isinstance(x, (int, float)):
            n.inputs[i].default_value = x
        else:
            nt.links.new(x, n.inputs[i])
    return n.outputs[0]


def additive(nt, out, color, strength):
    """Pure light: emission added on top of whatever is behind."""
    em = nt.nodes.new('ShaderNodeEmission')
    if isinstance(color, tuple):
        em.inputs['Color'].default_value = (*color, 1)
    else:
        nt.links.new(color, em.inputs['Color'])
    if isinstance(strength, (int, float)):
        em.inputs['Strength'].default_value = strength
    else:
        nt.links.new(strength, em.inputs['Strength'])
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    add = nt.nodes.new('ShaderNodeAddShader')
    nt.links.new(tr.outputs[0], add.inputs[0])
    nt.links.new(em.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs['Surface'])


def principled(nt, base, rough, metallic=0.0, emit=None, emit_strength=0.0):
    p = nt.nodes.new('ShaderNodeBsdfPrincipled')
    p.inputs['Base Color'].default_value = (*base, 1)
    p.inputs['Roughness'].default_value = rough
    p.inputs['Metallic'].default_value = metallic
    if emit:
        p.inputs['Emission Color'].default_value = (*emit, 1)
        p.inputs['Emission Strength'].default_value = emit_strength
    return p


# hologram units: fresnel rim + wireframe + rolling scan lines, tinted per object
def holo_material(name, gain):
    mat, nt, out = new_mat(name)
    oi = nt.nodes.new('ShaderNodeObjectInfo')
    lw = nt.nodes.new('ShaderNodeLayerWeight')
    lw.inputs['Blend'].default_value = 0.3
    wire = nt.nodes.new('ShaderNodeWireframe')
    wire.use_pixel_size = True
    wire.inputs['Size'].default_value = 1.3
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(geo.outputs['Position'], sep.inputs[0])
    scan = m(nt, 'SINE', m(nt, 'SUBTRACT', m(nt, 'MULTIPLY', sep.outputs['Z'], 85.0), value(nt, 'scan')))
    scan = m(nt, 'MULTIPLY', m(nt, 'GREATER_THAN', scan, 0.55), 0.55)
    fac = m(nt, 'ADD', m(nt, 'MULTIPLY', lw.outputs['Facing'], 1.6), m(nt, 'MULTIPLY', wire.outputs['Fac'], 3.5))
    fac = m(nt, 'ADD', m(nt, 'ADD', fac, scan), 0.06)
    additive(nt, out, oi.outputs['Color'], m(nt, 'MULTIPLY', m(nt, 'MULTIPLY', fac, oi.outputs['Alpha']), gain))
    return mat


mat_holo = holo_material('Hologram', 0.75)
mat_missile = holo_material('Missile', 1.2)
mat_dome = holo_material('BlastDome', 1.6)

mat_exhaust, nt, out = new_mat('Exhaust')
additive(nt, out, (0.75, 1.0, 0.65), 9.0)

# table grid: radial power-on reveal and a shockwave travelling along the lines
mat_grid, nt, out = new_mat('Grid')
geo = nt.nodes.new('ShaderNodeNewGeometry')
ln = nt.nodes.new('ShaderNodeVectorMath')
ln.operation = 'LENGTH'
nt.links.new(geo.outputs['Position'], ln.inputs[0])
r = ln.outputs['Value']
attr = nt.nodes.new('ShaderNodeAttribute')
attr.attribute_name = 'w'
R = value(nt, 'grid_R')
reveal = m(nt, 'DIVIDE', m(nt, 'SUBTRACT', R, r), 1.2, clamp=True)
lead = m(nt, 'MULTIPLY', m(nt, 'SUBTRACT', 1.0, m(nt, 'DIVIDE', m(nt, 'ABSOLUTE', m(nt, 'SUBTRACT', r, R)), 0.6), clamp=True), value(nt, 'grid_lead'))
ring = m(nt, 'MULTIPLY', m(nt, 'SUBTRACT', 1.0, m(nt, 'DIVIDE', m(nt, 'ABSOLUTE', m(nt, 'SUBTRACT', r, value(nt, 'ring_r'))), 0.7), clamp=True), value(nt, 'ring_amp'))
s = m(nt, 'ADD', m(nt, 'ADD', m(nt, 'MULTIPLY', reveal, value(nt, 'grid_settle', 1.0)), lead), ring)
additive(nt, out, GREEN, m(nt, 'MULTIPLY', m(nt, 'MULTIPLY', s, attr.outputs['Fac']), 2.2))

mat_ring, nt, out = new_mat('Shockwave')
additive(nt, out, PALE, value(nt, 'ring_str'))

mat_points, nt, out = new_mat('Particles')
attr = nt.nodes.new('ShaderNodeAttribute')
attr.attribute_name = 'col'
additive(nt, out, attr.outputs['Color'], value(nt, 'p_str'))

mat_tracer, nt, out = new_mat('Tracer')
additive(nt, out, (0.6, 1.0, 0.75), 14.0)

mat_dust, nt, out = new_mat('Dust')
additive(nt, out, GREEN, value(nt, 'dust_str'))

mat_bar, nt, out = new_mat('Bar')
additive(nt, out, GREEN, 9.0)

mat_trim, nt, out = new_mat('Trim')
em = nt.nodes.new('ShaderNodeEmission')
em.inputs['Color'].default_value = (*GREEN, 1)
nt.links.new(value(nt, 'power'), em.inputs['Strength'])
nt.links.new(em.outputs[0], out.inputs['Surface'])

mat_table, nt, out = new_mat('TableGlass')
p = principled(nt, (0.006, 0.012, 0.010), 0.09)
nt.links.new(p.outputs[0], out.inputs['Surface'])

mat_floor, nt, out = new_mat('Floor')
p = principled(nt, (0.012, 0.016, 0.014), 0.45)
nt.links.new(p.outputs[0], out.inputs['Surface'])


def text_material(name, base, rough, metallic, emit, emit_strength):
    mat, nt, out = new_mat(name)
    p = principled(nt, base, rough, metallic, emit, 1.0)
    nt.links.new(m(nt, 'MULTIPLY', value(nt, 'text_glow', 1.0), emit_strength), p.inputs['Emission Strength'])
    tr = nt.nodes.new('ShaderNodeBsdfTransparent')
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(value(nt, 'text_reveal'), mix.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(p.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    return mat


mat_text_front = text_material('TextFront', (0.1, 1.0, 0.35), 0.3, 0.0, (0.04, 1.0, 0.2), 2.6)
mat_text_side = text_material('TextSide', (0.02, 0.5, 0.2), 0.22, 1.0, GREEN, 0.5)

# ---------------------------------------------------------------- world, lights
world = bpy.data.worlds.new('World')
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes['Background']
bg.inputs['Color'].default_value = (0.001, 0.004, 0.0025, 1)

key = add_obj('Key', bpy.data.lights.new('Key', 'AREA'))
key.data.size = 9
key.data.energy = 260
key.data.color = (0.7, 1.0, 0.85)
key.location = (0, -1.5, 7)
key.visible_glossy = False

back = add_obj('Back', bpy.data.lights.new('Back', 'AREA'))
back.data.size = 5
back.data.energy = 500
back.data.color = (0.5, 1.0, 0.7)
back.location = (0, 7, 3.2)
back.rotation_euler = (math.radians(-65), 0, 0)
back.visible_glossy = False

flash = add_obj('Flash', bpy.data.lights.new('Flash', 'POINT'))
flash.data.shadow_soft_size = 0.4
flash.data.color = (0.6, 1.0, 0.75)
flash.location = (0, 0, 0.7)
flash.data.energy = 0
flash.visible_glossy = False

# ---------------------------------------------------------------- table
def box(bm, sx, sy, sz, x, y, z):
    bmesh.ops.create_cube(bm, size=1.0, matrix=Matrix.Translation((x, y, z)) @ Matrix.Diagonal((sx, sy, sz, 1)))


def mesh_from(bm, name):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    return me


TX, TY = 7.0, 4.1  # slab half extents
bm = bmesh.new()
box(bm, TX * 2, TY * 2, 0.7, 0, 0, -0.35)
slab = add_obj('Table', mesh_from(bm, 'Table'))
slab.data.materials.append(mat_table)
bev = slab.modifiers.new('Bevel', 'BEVEL')
bev.width, bev.segments = 0.05, 3

bm = bmesh.new()
for sy in (-1, 1):
    box(bm, TX * 2 + 0.04, 0.03, 0.035, 0, sy * (TY + 0.005), -0.16)
for sx in (-1, 1):
    box(bm, 0.03, TY * 2 + 0.04, 0.035, sx * (TX + 0.005), 0, -0.16)
trim = add_obj('Trim', mesh_from(bm, 'Trim'))
trim.data.materials.append(mat_trim)

bm = bmesh.new()
bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=60, matrix=Matrix.Translation((0, 0, -2.4)))
floor = add_obj('Floor', mesh_from(bm, 'Floor'))
floor.data.materials.append(mat_floor)

# grid lines as thin strips just above the glass
GX, GY = 6.6, 3.7
bm = bmesh.new()
weights = []


def strip(x0, y0, x1, y1, w, weight):
    hx, hy = (w / 2, 0) if x0 == x1 else (0, w / 2)
    z = 0.004
    vs = [bm.verts.new(v) for v in ((x0 - hx, y0 - hy, z), (x1 + hx, y0 - hy, z), (x1 + hx, y1 + hy, z), (x0 - hx, y1 + hy, z))]
    bm.faces.new(vs)
    weights.extend([weight] * 4)


n = int(GX / 0.5)
for i in range(-n, n + 1):
    x = i * 0.5
    major = i % 4 == 0
    strip(x, -GY, x, GY, 0.03 if major else 0.012, 1.2 if major else 0.45)
n = int(GY / 0.5)
for j in range(-n, n + 1):
    y = j * 0.5
    major = j % 4 == 0
    strip(-GX, y, GX, y, 0.03 if major else 0.012, 1.2 if major else 0.45)
for sy in (-1, 1):
    strip(-GX, sy * GY, GX, sy * GY, 0.05, 3.5)
for sx in (-1, 1):
    strip(sx * GX, -GY, sx * GX, GY, 0.05, 3.5)
grid_me = mesh_from(bm, 'Grid')
wa = grid_me.color_attributes.new('w', 'FLOAT_COLOR', 'POINT')
wv = np.array(weights, dtype=np.float32)
wa.data.foreach_set('color', np.stack([wv, wv, wv, np.ones_like(wv)], axis=1).ravel())
grid = add_obj('Grid', grid_me)
grid.data.materials.append(mat_grid)

# shockwave annulus (scaled per frame)
bm = bmesh.new()
seg = 96
inner = [bm.verts.new((math.cos(a) * 0.96, math.sin(a) * 0.96, 0)) for a in np.linspace(0, math.tau, seg, endpoint=False)]
outer = [bm.verts.new((math.cos(a), math.sin(a), 0)) for a in np.linspace(0, math.tau, seg, endpoint=False)]
for i in range(seg):
    bm.faces.new((inner[i], inner[(i + 1) % seg], outer[(i + 1) % seg], outer[i]))
shock = add_obj('Shockwave', mesh_from(bm, 'Shockwave'))
shock.data.materials.append(mat_ring)
shock.location = (0, 0, 0.012)

# ---------------------------------------------------------------- units
def cone(bm, r1, r2, depth, segs, x, y, z, rot=None):
    mat = Matrix.Translation((x, y, z))
    if rot is not None:
        mat = mat @ rot
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r1, radius2=r2, depth=depth, matrix=mat)


ROT_X = Matrix.Rotation(math.pi / 2, 4, 'Y')  # cone axis along +X


def unit_infantry():
    bm = bmesh.new()
    cone(bm, 0.19, 0.19, 0.025, 16, 0, 0, 0.0125)
    cone(bm, 0.07, 0.05, 0.2, 6, 0, 0.055, 0.12)
    cone(bm, 0.07, 0.05, 0.2, 6, 0, -0.055, 0.12)
    cone(bm, 0.1, 0.14, 0.24, 6, 0, 0, 0.33)
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.075, matrix=Matrix.Translation((0.01, 0, 0.53)))
    box(bm, 0.34, 0.04, 0.05, 0.16, -0.12, 0.36)
    box(bm, 0.05, 0.1, 0.2, -0.1, 0, 0.36)
    return mesh_from(bm, 'Infantry')


def unit_tank():
    bm = bmesh.new()
    cone(bm, 0.52, 0.52, 0.025, 24, 0, 0, 0.0125)
    box(bm, 0.8, 0.14, 0.16, 0, 0.19, 0.1)
    box(bm, 0.8, 0.14, 0.16, 0, -0.19, 0.1)
    box(bm, 0.7, 0.34, 0.16, 0, 0, 0.2)
    cone(bm, 0.17, 0.13, 0.12, 8, -0.06, 0, 0.34)
    cone(bm, 0.025, 0.025, 0.5, 6, 0.3, 0, 0.35, ROT_X)
    return mesh_from(bm, 'Tank')


def unit_walker():
    bm = bmesh.new()
    cone(bm, 0.42, 0.42, 0.025, 24, 0, 0, 0.0125)
    for sy in (-1, 1):
        box(bm, 0.22, 0.12, 0.06, 0.03, sy * 0.17, 0.05)
        box(bm, 0.09, 0.09, 0.3, -0.03, sy * 0.17, 0.2)
        box(bm, 0.11, 0.11, 0.26, 0.04, sy * 0.17, 0.44)
        box(bm, 0.2, 0.14, 0.14, 0.0, sy * 0.36, 0.78)
        cone(bm, 0.04, 0.04, 0.42, 6, 0.22, sy * 0.36, 0.7, ROT_X)
    box(bm, 0.36, 0.5, 0.2, 0, 0, 0.6)
    box(bm, 0.3, 0.38, 0.22, 0.02, 0, 0.8)
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.09, matrix=Matrix.Translation((0.1, 0, 0.96)))
    return mesh_from(bm, 'Walker')


ME_INF, ME_TANK, ME_WALK = unit_infantry(), unit_tank(), unit_walker()
for me in (ME_INF, ME_TANK, ME_WALK):
    me.materials.append(mat_holo)

units = []


def add_unit(me, side, x, y, height):
    ob = add_obj(f'Unit{len(units):02d}', me)
    ob.rotation_euler = (0, 0, 0 if side < 0 else math.pi)
    units.append(dict(ob=ob, side=side, x0=side * x, y=y, height=height, id=len(units),
                      spawn=0.16 + rng.random() * 0.42, phase=rng.random() * 6.28,
                      color=GREEN if side < 0 else PALE))


for side in (-1, 1):
    for c in range(3):
        for rw in range(5):
            add_unit(ME_INF, side, 2.3 + c * 0.62 + (rng.random() - 0.5) * 0.12, (rw - 2) * 0.72 + (rng.random() - 0.5) * 0.16, 0.6)
    add_unit(ME_TANK, side, 4.5, 2.55, 0.42)
    add_unit(ME_TANK, side, 4.5, -2.55, 0.42)
    add_unit(ME_WALK, side, 4.9, 0, 1.05)

CHARGE_DIST = 1.35  # the armies stop short; the missile lands between them


def unit_x(u, t):
    c = float(clamp01((t - T_CHARGE) / (T_CLASH - T_CHARGE))) ** 1.7
    return u['x0'] - u['side'] * CHARGE_DIST * c


KEY_FRAMES = range(-2, NF + 3)
SHOCK_SPEED = 16.0
for u in units:
    ob = u['ob']
    xc = unit_x(u, T_CLASH)
    r0 = math.hypot(xc, u['y']) + 1e-6
    dx, dy = xc / r0, u['y'] / r0
    yaw = 0 if u['side'] < 0 else math.pi
    spin = (rng.random(3) - 0.5) * 16
    push = 14.0 / (0.7 + 0.25 * r0)
    lift = 5.0 + rng.random() * 8.0
    for f in KEY_FRAMES:
        t = f / FPS
        s = float(clamp01((t - u['spawn']) / 0.22))
        flick = 1.0 if s >= 1 else (1.0 if hash01(u['id'], f) > 0.35 else 0.15)
        tb = t - T_CLASH - r0 / SHOCK_SPEED  # time since the blast wave reached this unit
        e = (1 - math.exp(-4 * tb)) / 4 if tb > 0 else 0.0
        vanish = 1 - float(smooth(0.04, 0.3, tb))
        alpha = (0.35 + 0.65 * s) * flick * vanish if s > 0 else 0.0
        charging = float(smooth(T_CHARGE, T_CHARGE + 0.15, t)) * (1 - float(smooth(T_CLASH - 0.1, T_CLASH, t)))
        ob.location = (unit_x(u, t) + dx * push * e, u['y'] + dy * push * e,
                       abs(math.sin(t * 26 + u['phase'])) * 0.035 * charging + lift * e)
        tt = max(tb, 0.0)
        ob.rotation_euler = (spin[0] * tt, spin[1] * tt, yaw + spin[2] * tt)
        ob.scale = (1, 1, 0.05 + 0.95 * float(ease_out(s)))
        ob.color = (*u['color'], alpha)
        ob.keyframe_insert('location', frame=f)
        ob.keyframe_insert('rotation_euler', frame=f)
        ob.keyframe_insert('scale', frame=f)
        ob.keyframe_insert('color', frame=f)

# ---------------------------------------------------------------- streak meshes (particles, tracers)
OFFS = np.array([[math.cos(a), 0.0, math.sin(a)] for a in (math.pi / 2, math.pi * 7 / 6, math.pi * 11 / 6)])


def streak_mesh(name, n, material):
    faces = []
    for i in range(n):
        b = i * 6
        faces += [(b, b + 1, b + 2), (b + 3, b + 5, b + 4)]
        for k in range(3):
            j = (k + 1) % 3
            faces.append((b + k, b + j, b + 3 + j, b + 3 + k))
    me = bpy.data.meshes.new(name)
    me.from_pydata([(0, 0, 0)] * (n * 6), [], faces)
    me.materials.append(material)
    return add_obj(name, me)


def streak_coords(tail, head, size):
    """tail, head: (n,3); size: (n,). Returns flat coords for n prisms."""
    o = OFFS[None, :, :] * size[:, None, None]
    co = np.concatenate([tail[:, None, :] + o, head[:, None, :] + o], axis=1)
    return co.astype(np.float32).ravel()


N_TR = 76
tracers = []
for i in range(N_TR):
    side = 1 if i % 2 else -1
    mine = [u for u in units if u['side'] == side]
    theirs = [u for u in units if u['side'] != side]
    tracers.append(dict(a=mine[rng.integers(len(mine))], b=theirs[rng.integers(len(theirs))],
                        t0=0.62 + rng.random() * (T_CLASH - 0.74), dur=0.1 + rng.random() * 0.06))
tracer_ob = streak_mesh('Tracers', N_TR, mat_tracer)


def tracer_coords(t):
    tail = np.zeros((N_TR, 3))
    head = np.zeros((N_TR, 3))
    size = np.zeros(N_TR)
    for i, tr in enumerate(tracers):
        u = (t - tr['t0']) / tr['dur']
        if u <= 0 or u >= 1.25 or t >= T_CLASH:
            continue
        a = np.array([unit_x(tr['a'], t), tr['a']['y'], tr['a']['height'] * 0.6])
        b = np.array([unit_x(tr['b'], t), tr['b']['y'], tr['b']['height'] * 0.5])
        tail[i] = a + (b - a) * clamp01(u - 0.3)
        head[i] = a + (b - a) * clamp01(u)
        size[i] = 0.012
    return streak_coords(tail, head, size)


# ---------------------------------------------------------------- missile
M_T0 = 1.75
M_START = np.array([7.5, 5.5, 8.5])
M_END = np.array([0.0, 0.0, 0.2])
M_DIR = (M_END - M_START) / np.linalg.norm(M_END - M_START)


def missile_pos(t):
    u = float(clamp01((t - M_T0) / (T_CLASH - M_T0)))
    return M_START + (M_END - M_START) * u ** 1.4


bm = bmesh.new()
cone(bm, 0.1, 0.1, 0.9, 10, 0, 0, 0, ROT_X)
cone(bm, 0.1, 0.006, 0.36, 10, 0.63, 0, 0, ROT_X)
cone(bm, 0.07, 0.1, 0.1, 10, -0.5, 0, 0, ROT_X)
for a in range(4):
    rot = Matrix.Rotation(a * math.pi / 2, 4, 'X')
    bmesh.ops.create_cube(bm, size=1.0, matrix=rot @ Matrix.Translation((-0.32, 0, 0.17)) @ Matrix.Diagonal((0.26, 0.015, 0.16, 1)))
missile = add_obj('Missile', mesh_from(bm, 'Missile'))
missile.data.materials.append(mat_missile)
missile.rotation_mode = 'QUATERNION'
missile.rotation_quaternion = Vector(M_DIR).to_track_quat('X', 'Z')
missile.scale = (1.5, 1.5, 1.5)
missile_light = add_obj('MissileLight', bpy.data.lights.new('MissileLight', 'POINT'))
missile_light.data.color = (0.7, 1.0, 0.7)
missile_light.data.shadow_soft_size = 0.2
missile_light.visible_glossy = False
for f in KEY_FRAMES:
    t = f / FPS
    missile.location = missile_pos(t)
    missile.color = (0.75, 1.0, 0.8, 1.0 if M_T0 <= t < T_CLASH else 0.0)
    missile_light.location = missile_pos(t) - M_DIR * 0.7
    missile.keyframe_insert('location', frame=f)
    missile.keyframe_insert('color', frame=f)
    missile_light.keyframe_insert('location', frame=f)

N_EX = 16
exhaust_ob = streak_mesh('Exhaust', N_EX, mat_exhaust)


def exhaust_coords(t):
    tail = np.zeros((N_EX, 3))
    head = np.zeros((N_EX, 3))
    size = np.zeros(N_EX)
    if M_T0 <= t < T_CLASH:
        for i in range(N_EX):
            head[i] = missile_pos(t - i * 0.011) - M_DIR * 0.85
            tail[i] = missile_pos(t - (i + 1) * 0.011) - M_DIR * 0.85
            size[i] = 0.1 * (1 - i / N_EX) ** 1.5
    return streak_coords(tail, head, size)


# blast dome: a hologram shell racing outward from the impact
bm = bmesh.new()
bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.0)
dome = add_obj('BlastDome', mesh_from(bm, 'BlastDome'))
dome.data.materials.append(mat_dome)
for f in KEY_FRAMES:
    tc = f / FPS - T_CLASH
    sc = 0.3 + 10.0 * (1 - math.exp(-tc * 3.5)) if tc > 0 else 0.0
    dome.scale = (sc, sc, sc * 0.8)
    dome.rotation_euler = (0, 0, tc * 1.5)
    dome.color = (*PALE, math.exp(-tc * 7.5) if tc > 0 else 0.0)
    dome.keyframe_insert('scale', frame=f)
    dome.keyframe_insert('rotation_euler', frame=f)
    dome.keyframe_insert('color', frame=f)

# dust motes for depth and bokeh
bm = bmesh.new()
for _ in range(240):
    pos = ((rng.random() - 0.5) * 18, (rng.random() - 0.6) * 14, rng.random() * 4.2 + 0.1)
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.006 + rng.random() * 0.012, matrix=Matrix.Translation(pos))
dust = add_obj('Dust', mesh_from(bm, 'Dust'))
dust.data.materials.append(mat_dust)
for f in (-2, NF + 2):
    dust.location = (0, 0, f / FPS * 0.2)
    dust.keyframe_insert('location', frame=f)

# ---------------------------------------------------------------- channel name
name = str(CFG.get('name') or 'YOUR CHANNEL').upper()
font = bpy.data.fonts.load(os.path.join(HERE, 'fonts', 'Orbitron-Black.otf'))
cu = bpy.data.curves.new('NameCurve', 'FONT')
cu.body = name
cu.font = font
cu.align_x = 'CENTER'
cu.space_character = 1.08
cu.extrude = 0.07
cu.bevel_depth = 0.012
cu.bevel_resolution = 2
tmp = add_obj('NameCurve', cu)
bpy.context.view_layer.update()
text_me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
bpy.data.objects.remove(tmp)

co = np.zeros(len(text_me.vertices) * 3)
text_me.vertices.foreach_get('co', co)
co = co.reshape(-1, 3)
lo, hi = co.min(0), co.max(0)
scale = min(TEXT_W / (hi[0] - lo[0]), 1.5 / (hi[1] - lo[1]))
cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
# curve space (x right, y up, z toward viewer) -> world (x, -z, y)
world_co = np.stack([(co[:, 0] - cx) * scale, -co[:, 2] * scale, (co[:, 1] - cy) * scale + TEXT_Z], axis=1)
text_me.vertices.foreach_set('co', world_co.ravel())
text_me.update()
TEXT_HALF_H = (hi[1] - lo[1]) * scale / 2
text_me.materials.append(mat_text_front)
text_me.materials.append(mat_text_side)
for poly in text_me.polygons:
    poly.material_index = 0 if poly.normal.y < -0.9 else 1
text_ob = add_obj('Name', text_me)

# particle targets: random points on the front faces
text_me.calc_loop_triangles()
tris = [lt for lt in text_me.loop_triangles if lt.normal.y < -0.9]
tri_v = np.array([[world_co[v] for v in lt.vertices] for lt in tris])
tri_a = np.array([lt.area for lt in tris])
N_P = 11000
pick = rng.choice(len(tris), size=N_P, p=tri_a / tri_a.sum())
u1, u2 = rng.random(N_P), rng.random(N_P)
flip = u1 + u2 > 1
u1[flip], u2[flip] = 1 - u1[flip], 1 - u2[flip]
P_TARGET = tri_v[pick, 0] + (tri_v[pick, 1] - tri_v[pick, 0]) * u1[:, None] + (tri_v[pick, 2] - tri_v[pick, 0]) * u2[:, None]
P_TARGET[:, 1] -= 0.03 + rng.random(N_P) * 0.03

src = rng.integers(len(units), size=N_P)
P_ORIGIN = np.array([[unit_x(units[i], T_CLASH), units[i]['y'], 0.0] for i in src])
P_ORIGIN[:, :2] += (rng.random((N_P, 2)) - 0.5) * 0.3
P_ORIGIN[:, 2] = rng.random(N_P) * np.array([units[i]['height'] for i in src])
# each unit's debris waits for the blast wave; the rest is the fireball at the impact point
P_T0 = np.hypot(P_ORIGIN[:, 0], P_ORIGIN[:, 1]) / SHOCK_SPEED
core = rng.random(N_P) < 0.4
P_ORIGIN[core] = (rng.random((int(core.sum()), 3)) - 0.5) * 0.4 + np.array([0, 0, 0.3])
P_T0[core] = 0.0
ang, el, sp = rng.random(N_P) * math.tau, rng.random(N_P) * 1.2, 4 + rng.random(N_P) * 13
P_VEL = np.stack([np.cos(ang) * np.cos(el) * sp, np.sin(ang) * np.cos(el) * sp, np.sin(el) * sp * 0.8 + 1.0], axis=1)
P_DELAY = rng.random(N_P) * 0.14
P_SEED = rng.random(N_P)
P_SIZE = 0.009 + rng.random(N_P) * 0.012

particle_ob = streak_mesh('Particles', N_P, mat_points)
mixc = rng.random(N_P)[:, None] ** 2
pc = np.array(GREEN) * (1 - mixc) + np.array(PALE) * mixc
pc = np.concatenate([pc, np.ones((N_P, 1))], axis=1)
ca = particle_ob.data.color_attributes.new('col', 'FLOAT_COLOR', 'POINT')
ca.data.foreach_set('color', np.repeat(pc, 6, axis=0).astype(np.float32).ravel())


def particle_pos(t):
    tc = max(t - T_CLASH, 0.0)
    e = ((1 - np.exp(-4.5 * np.maximum(tc - P_T0, 0.0))) / 4.5)[:, None]
    k = ease_in_out((tc - 0.1 - P_DELAY) / 0.3)[:, None]
    drift = max(0.0, t - T_LOCK - 0.05) * (P_SEED - 0.3) * 0.5
    tgt = P_TARGET.copy()
    tgt[:, 1] -= drift * 0.9
    tgt[:, 2] += np.maximum(drift, 0) * 0.6
    return (P_ORIGIN + P_VEL * e) * (1 - k) + tgt * k


# underline bar
bm = bmesh.new()
box(bm, 1.0, 0.03, 0.035, 0, 0, 0)
bar = add_obj('Bar', mesh_from(bm, 'Bar'))
bar.data.materials.append(mat_bar)
bar.location = (0, -0.05, TEXT_Z - TEXT_HALF_H - 0.3)
for f in KEY_FRAMES:
    bar.scale = (6.4 * float(ease_out((f / FPS - T_LOCK) / 0.35)), 1, 1)
    bar.keyframe_insert('scale', frame=f)

# ---------------------------------------------------------------- camera
CAM_KEYS = [
    (0.00, (-10.5, -5.0, 0.9), (-3.0, 0.0, 0.3)),
    (1.00, (-4.6, -7.4, 2.0), (-0.4, 0.0, 0.4)),
    (1.90, (-1.6, -8.2, 2.3), (0.0, 0.0, 0.5)),
    (2.50, (0.0, -6.2, 1.6), (0.0, 0.0, 0.6)),
    (3.10, (0.0, -8.7, 2.2), (0.0, 0.0, 1.72)),
    (5.00, (0.0, -9.3, 2.27), (0.0, 0.0, 1.74)),
]


def hermite(idx, t):
    K = CAM_KEYS
    t = min(max(t, K[0][0]), K[-1][0])
    i = 0
    while i < len(K) - 2 and t > K[i + 1][0]:
        i += 1
    a, b = K[i], K[i + 1]
    dt = b[0] - a[0]
    u = (t - a[0]) / dt

    def tan(j):
        if j == 0:
            return (np.array(K[1][idx]) - np.array(K[0][idx])) / (K[1][0] - K[0][0])
        if j == len(K) - 1:
            return 0.25 * (np.array(K[j][idx]) - np.array(K[j - 1][idx])) / (K[j][0] - K[j - 1][0])
        return (np.array(K[j + 1][idx]) - np.array(K[j - 1][idx])) / (K[j + 1][0] - K[j - 1][0])

    u2, u3 = u * u, u * u * u
    return ((2 * u3 - 3 * u2 + 1) * np.array(a[idx]) + (u3 - 2 * u2 + u) * dt * tan(i)
            + (-2 * u3 + 3 * u2) * np.array(b[idx]) + (u3 - u2) * dt * tan(i + 1))


FOV = 40.0
cam_data = bpy.data.cameras.new('Camera')
cam_data.sensor_fit = 'VERTICAL'
cam_data.sensor_height = 24
cam_data.clip_start, cam_data.clip_end = 0.05, 200
cam = add_obj('Camera', cam_data)
cam.rotation_mode = 'QUATERNION'
scene.camera = cam
focus = add_obj('Focus', None)
cam_data.dof.use_dof = True
cam_data.dof.focus_object = focus
cam_data.dof.aperture_fstop = 1.5

prev_q = None
for f in KEY_FRAMES:
    t = f / FPS
    tc = t - T_CLASH
    p, l = hermite(1, t), hermite(2, t)
    # tilt up to catch the missile, then follow it down to the impact
    follow = 0.42 * float(smooth(1.5, 1.95, t)) * (1 - float(smooth(T_CLASH, T_CLASH + 0.3, t)))
    l = l + (missile_pos(t) - l) * follow
    shake = 0.3 * math.exp(-tc * 6) if tc > 0 else 0.0
    p = p + np.array([math.sin(t * 91) * shake, 0, math.sin(t * 117 + 1) * shake])
    q = (Vector(l) - Vector(p)).to_track_quat('-Z', 'Y')
    if prev_q is not None and q.dot(prev_q) < 0:
        q.negate()
    prev_q = q.copy()
    cam.location = p
    cam.rotation_quaternion = q
    fov = FOV + (7 * math.exp(-tc * 5) if tc > 0 else 0)
    cam_data.lens = 12 / math.tan(math.radians(fov) / 2)
    focus.location = l
    cam.keyframe_insert('location', frame=f)
    cam.keyframe_insert('rotation_quaternion', frame=f)
    cam_data.keyframe_insert('lens', frame=f)
    focus.keyframe_insert('location', frame=f)

# ---------------------------------------------------------------- per frame state
def apply_frame(f):
    t = f / FPS
    tc = t - T_CLASH
    power = float(smooth(0, 0.1, t)) * (0.5 if t < 0.2 and hash01(3, f) < 0.3 else 1.0)
    setv('power', 7.0 * power)
    setv('scan', t * 14)
    setv('grid_R', float(ease_out(t / 0.55)) * 13.0)
    setv('grid_lead', 2.0 if t < 0.6 else 0.0)
    setv('grid_settle', power * (1 - 0.35 * float(smooth(T_CLASH + 0.3, T_CLASH + 0.9, t))))
    if tc > 0:
        rs = tc * SHOCK_SPEED
        setv('ring_r', rs)
        setv('ring_amp', 5.0 * math.exp(-tc * 2.6))
        setv('ring_str', 14.0 * math.exp(-tc * 5.5))
        shock.scale = (rs, rs, 1)
        flash.data.energy = 16000 * math.exp(-tc * 7)
    else:
        setv('ring_r', -10)
        setv('ring_amp', 0)
        setv('ring_str', 0)
        shock.scale = (0, 0, 1)
        flash.data.energy = 0
    setv('dust_str', 2.0 * float(smooth(0.1, 0.5, t)))

    tracer_ob.data.vertices.foreach_set('co', tracer_coords(t))
    tracer_ob.data.update()
    exhaust_ob.data.vertices.foreach_set('co', exhaust_coords(t))
    exhaust_ob.data.update()
    missile_light.data.energy = 900 * float(smooth(M_T0, M_T0 + 0.2, t)) if t < T_CLASH else 0.0

    if tc > 0:
        head = particle_pos(t)
        tail = particle_pos(t - 0.5 / FPS)
        particle_ob.data.vertices.foreach_set('co', streak_coords(tail, head, np.where(tc > P_T0, P_SIZE, 0.0)))
        setv('p_str', 3.2 * (1 - 0.985 * float(smooth(T_LOCK, T_LOCK + 0.3, t))))
    else:
        particle_ob.data.vertices.foreach_set('co', np.zeros(N_P * 18, dtype=np.float32))
        setv('p_str', 0)
    particle_ob.data.update()

    lock = float(smooth(T_LOCK - 0.04, T_LOCK + 0.08, t))
    flick = (1.0 if hash01(7, f) > 0.3 else 0.4) if t < T_LOCK + 0.14 else 1.0
    setv('text_reveal', lock * flick)
    setv('text_glow', 1.0 + 1.2 * (1 - float(ease_out((t - T_LOCK) / 0.4))))


# ---------------------------------------------------------------- render
r = scene.render
r.engine = 'CYCLES'
r.resolution_x, r.resolution_y, r.resolution_percentage = 1920, 1080, args.scale
r.use_motion_blur = True
r.motion_blur_shutter = 0.5
r.use_persistent_data = True
r.image_settings.file_format = 'OPEN_EXR'
r.image_settings.color_depth = '16'
r.image_settings.exr_codec = 'ZIP'
cy = scene.cycles
cy.device = 'CPU'
cy.samples = args.samples
cy.use_adaptive_sampling = True
cy.adaptive_threshold = 0.03
cy.use_denoising = True
cy.denoiser = 'OPENIMAGEDENOISE'
cy.max_bounces = 5
cy.diffuse_bounces = 1
cy.glossy_bounces = 3
cy.transmission_bounces = 2
cy.transparent_max_bounces = 32
cy.sample_clamp_indirect = 6
cy.caustics_reflective = cy.caustics_refractive = False

if args.save:
    scene.frame_set(NF - 20)
    apply_frame(NF - 20)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.save))

frames = [int(x) for x in args.frames.split(',')] if args.frames else list(range(NF))
os.makedirs(args.out, exist_ok=True)
for f in frames:
    path = os.path.join(args.out, f'f{f:04d}.exr')
    if not args.frames and os.path.exists(path):
        continue  # resume
    scene.frame_set(f)
    apply_frame(f)
    r.filepath = path
    bpy.ops.render.render(write_still=True)
    print(f'[stinger] frame {f} done', flush=True)
