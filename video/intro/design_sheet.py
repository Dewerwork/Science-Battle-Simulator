"""Render the character design views: python design_sheet.py outdir [view ...] [--samples 40] [--scale 1]

Views: lineup, and <sergeant|brother|alpha|grunt>_<hero|front|side|back|head>.
"""
import argparse
import math
import os

import bpy
from mathutils import Vector

import build_greybox as G
import characters as C

WHO = {"sergeant": ("bro", 0), "brother": ("bro", 2), "alpha": ("gru", 0), "grunt": ("gru", 3)}
# yaw of the camera round the character (0 = facing it), camera height, target height, frame height
VIEWS = {"hero": (38, .9, 1.0), "front": (0, 1.0, 1.0), "side": (90, 1.0, 1.0), "back": (180, 1.0, 1.0), "head": (32, 0, .33)}
ap = argparse.ArgumentParser()
ap.add_argument("outdir")
ap.add_argument("views", nargs="*")
ap.add_argument("--samples", type=int, default=40)
ap.add_argument("--scale", type=float, default=1)
a = ap.parse_args()
views = a.views or ["lineup"] + [f"{w}_{v}" for w in WHO for v in VIEWS]


def pose(parts, side, i, rise):
    ang = G.bro_idle(1.0, i) if side == "bro" else G.grunt_idle(0, i, rise)
    parts["root"].location[2] += ang["z"] * parts["root"].scale[0] if side != "bro" else 0
    for k, v in ang.items():
        if k in parts:
            parts[k].rotation_euler = (0, v, 0)


def studio():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    g = G.box("Floor", (0, 0, -.5), (200, 200, 1), G.material("floor", (.20, .215, .22)))
    g.is_shadow_catcher = True
    sc.render.film_transparent = True
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (.20, .22, .235, 1)
    sc.world = w
    return sc


def light(cam_dir, tgt, size):
    """Key, cool fill and warm rim, all placed relative to the camera."""
    d = Vector((cam_dir.x, cam_dir.y, 0)).normalized()
    s = Vector((-d.y, d.x, 0))
    for pos, pw, col, sz in ((d * 1.5 - s * 1.6 + Vector((0, 0, 2.0)), 150, (1, .96, .9), 1.5),
                             (d * 1.5 + s * 2 + Vector((0, 0, .5)), 45, (.7, .88, 1), 2),
                             (-d * 1.6 + s * 1.3 + Vector((0, 0, 1.5)), 230, (1, .62, .35), .8),
                             (-d * 1.6 - s * 1.5 + Vector((0, 0, 1.3)), 130, (.65, .9, 1), .8)):
        l = bpy.data.lights.new("a", "AREA")
        l.energy, l.color, l.size = pw * size * size, col, sz * size
        o = bpy.data.objects.new("a", l)
        o.location = tgt + pos * size
        o.rotation_euler = (-pos).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.collection.objects.link(o)


def shoot(sc, name, pos, tgt, lens, res):
    c = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
    c.data.lens, c.location = lens, pos
    c.rotation_euler = (tgt - pos).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(c)
    sc.camera = c
    r = sc.render
    r.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", a.samples, True
    sc.cycles.max_bounces = 3
    sc.cycles.sample_clamp_indirect = 3
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    r.resolution_x, r.resolution_y = (int(k * a.scale) for k in res)
    r.filepath = os.path.join(os.path.abspath(a.outdir), name + ".png")
    r.use_file_extension = True
    bpy.ops.render.render(write_still=True)


for v in views:
    sc = studio()
    M = C.materials()
    if v == "lineup":
        cast = [("bro", 2, -2.75, .35, -62), ("bro", 0, -1.25, -.15, -58), ("gru", 0, 1.15, -.1, 236), ("gru", 3, 2.95, -.55, 230)]
        for side, i, x, y, yaw in cast:
            p = (C.build_brother if side == "bro" else C.build_grunt)(i, M)
            p["root"].location, p["root"].rotation_euler[2] = (x, y, 0), math.radians(yaw)
            pose(p, side, i, .55 if i == 0 else 0)
        tgt = Vector((.1, 0, 1.12))
        light(Vector((0, -1, 0)), tgt, 3.0)
        shoot(sc, v, Vector((.1, -11.5, 1.5)), tgt, 58, (1920, 860))
        continue
    who, view = v.split("_")
    side, i = WHO[who]
    p = (C.build_brother if side == "bro" else C.build_grunt)(i, M)
    pose(p, side, i, .3 if who == "alpha" else 0)
    yaw, dz, _ = VIEWS[view]
    d = Vector((math.cos(math.radians(yaw)), -math.sin(math.radians(yaw)), 0))
    bpy.context.view_layer.update()
    box = [o.matrix_world @ Vector(c) for o in p.values() if o.type == "MESH" for c in o.bound_box]
    lo, hi = (Vector(f(q[k] for q in box) for k in range(3)) for f in (min, max))
    if view == "head":
        hb = [p["head"].matrix_world @ Vector(c) for c in p["head"].bound_box]
        tgt, size = sum(hb, Vector()) / 8, .62 if side == "bro" else (1.15 if i == 0 else .85)
        dz = .12
    else:                 # one scale per character, so its views line up
        tgt, size = (lo + hi) / 2, max(hi.z - lo.z, hi.x - lo.x, hi.y - lo.y) * 1.08
        dz = .12
    s = Vector((-d.y, d.x, 0))
    light(d, tgt, size * .75)
    dist = size * 85 / 36
    shoot(sc, v, tgt + d * dist + Vector((0, 0, dz * dist)), tgt, 85, (900, 900))
