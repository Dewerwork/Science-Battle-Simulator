"""Render the two finished models for review.

    python show_models.py outdir [view ...] [--samples 32] [--scale 1]

Views: pair, leaders, <ram|sergeant|hopper|alpha>_<hero|front|side|back|head>.
"""
import argparse
import math
import os
import time

import bpy
from mathutils import Vector

import build_greybox as G
import characters
import hopper3d
import ram3d

VIEWS = {"hero": 40, "front": 0, "side": 90, "back": 180, "head": 38}


def materials(quick=False):
    """Colours from the concept boards; half the wear, as agreed. quick drops the slow shader nodes."""
    M = characters.materials()

    def tone(m, col, rough=None, wear=None, bump=None):
        nt = M[m].node_tree
        for n in nt.nodes:
            if n.type == "MIX_RGB" and not n.inputs[1].is_linked and tuple(n.inputs[1].default_value)[:3] != (.5, .5, .5):
                old = n.inputs[2].default_value
                k = old[0] / max(n.inputs[1].default_value[0], 1e-6)
                n.inputs[1].default_value = (*col, 1)
                n.inputs[2].default_value = (*[c * k for c in col], 1)
            if n.type == "BUMP" and bump is not None:
                n.inputs["Strength"].default_value = bump
        if rough is not None:
            nt.nodes["Principled BSDF"].inputs["Roughness"].default_value = rough

    def chips(m, *layers):
        """Flaked paint and grime: scattered, not only on edges."""
        nt = M[m].node_tree
        N, L = nt.nodes, nt.links
        b = N["Principled BSDF"]
        src = b.inputs["Base Color"].links[0].from_socket
        tex = next(n for n in N if n.type == "TEX_COORD")

        def layer(src, scale, detail, lo, hi, amt, col, rough):
            t, r, x = N.new("ShaderNodeTexNoise"), N.new("ShaderNodeMapRange"), N.new("ShaderNodeMixRGB")
            t.inputs["Scale"].default_value, t.inputs["Detail"].default_value, t.inputs["Roughness"].default_value = scale, detail, rough
            L.new(tex.outputs["Object"], t.inputs["Vector"])
            r.inputs["From Min"].default_value, r.inputs["From Max"].default_value, r.inputs["To Max"].default_value = lo, hi, amt
            L.new(t.outputs[0], r.inputs[0])
            L.new(r.outputs[0], x.inputs[0])
            L.new(src, x.inputs[1])
            x.inputs[2].default_value = (*col, 1)
            return x.outputs[0]
        out = src
        for k in layers or ((3.1, 6, .44, .66, .70, (.022, .034, .030), .62), (9.0, 8, .585, .600, .80, (.30, .33, .33), .70)):
            out = layer(out, *k)
        L.new(out, b.inputs["Base Color"])
    M["paint2"] = M["paint"].copy()
    M["rust"] = M["suit"].copy()
    M["ash"] = M["hide"].copy()
    M["black"] = G.material("Recess", (.004, .005, .006))
    M["dead"] = characters.materials()["gun"]
    tone("paint", (.030, .128, .138), .60)
    tone("paint2", (.015, .062, .069), .62)
    for m, k in (("hide", 130), ("shell", 90)):
        for n in M[m].node_tree.nodes:
            if n.type == "TEX_VORONOI":
                n.inputs["Scale"].default_value = k
    chips("paint")
    chips("paint2")
    chips("bone", (6, 7, .46, .68, .55, (.10, .085, .06), .65), (11, 8, .59, .605, .8, (.16, .17, .17), .7))
    chips("claw", (9, 7, .42, .68, .72, (.16, .085, .045), .7), (30, 6, .55, .75, .6, (.09, .05, .03), .7))
    for m, c, e in (("glow", (1, .17, .004), 1.05), ("visor", (.62, .93, 1), 1.3)):
        b = M[m].node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (0, 0, 0, 1)
        b.inputs["Emission Color"].default_value = (*c, 1)
        nt = M[m].node_tree         # each figure switches its own lights through ob["lit"]
        k, x = nt.nodes.new("ShaderNodeAttribute"), nt.nodes.new("ShaderNodeMath")
        k.attribute_type, k.attribute_name, x.operation = "OBJECT", "lit", "MULTIPLY"
        x.inputs[1].default_value = e
        nt.links.new(k.outputs["Fac"], x.inputs[0])
        nt.links.new(x.outputs[0], b.inputs["Emission Strength"])
    tone("rust", (.115, .058, .030), .7)
    tone("shell", (.040, .022, .024), .40, bump=.05)
    tone("hide", (.165, .066, .042), .55, bump=.16)
    tone("ash", (.075, .058, .054), .6)
    if quick:
        for m in M.values():
            for n in m.node_tree.nodes:
                if n.type in ("BEVEL", "AMBIENT_OCCLUSION"):
                    for l in list(n.outputs[0].links):
                        s = l.to_socket
                        m.node_tree.links.remove(l)
                        if s.node.type == "VECT_MATH":     # no edge found
                            s.default_value = (0, 0, 1)
                            s.node.inputs[1].default_value = (0, 0, 1)
                            for k in list(s.node.inputs[1].links):
                                m.node_tree.links.remove(k)
                        else:
                            s.default_value = 1
    tone("claw", (.52, .39, .24), .45, bump=.35)
    return M


def turn(parts, pose):
    for k, v in pose.items():
        parts[k].rotation_euler[1] = v


def drop(parts, lift=0.0):
    """Put the lowest point on the floor."""
    bpy.context.view_layer.update()
    low = min((o.matrix_world @ v.co).z for o in parts.values() if o.type == "MESH" for v in o.data.vertices)
    parts["root"].location.z += lift - low


def studio():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    g = G.box("Floor", (0, 0, -.5), (300, 300, 1), G.material("floor", (.12, .12, .115)))
    g.is_shadow_catcher = True
    sc.render.film_transparent = True
    w = bpy.data.worlds.new("w")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (.27, .275, .28, 1)
    sc.world = w
    return sc


def light(d, tgt, size):
    """Key, cool fill and two rims, placed relative to the camera."""
    d = Vector((d.x, d.y, 0)).normalized()
    s = Vector((-d.y, d.x, 0))
    for pos, pw, col, sz in ((d * 1.4 - s * 1.5 + Vector((0, 0, 2.0)), 170, (1, .95, .88), 1.1),
                             (d * 1.5 + s * 2 + Vector((0, 0, .6)), 50, (.72, .88, 1), 2),
                             (-d * 1.5 + s * 1.4 + Vector((0, 0, 1.6)), 130, (1, .74, .52), .7),
                             (-d * 1.5 - s * 1.5 + Vector((0, 0, 1.5)), 160, (.70, .90, 1), .7)):
        l = bpy.data.lights.new("a", "AREA")
        l.energy, l.color, l.size = pw * size * size, col, sz * size
        o = bpy.data.objects.new("a", l)
        o.location = tgt + pos * size
        o.rotation_euler = (-pos).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.collection.objects.link(o)


def shoot(sc, path, pos, tgt, lens, res, samples, scale):
    c = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
    c.data.lens, c.location = lens, pos
    c.rotation_euler = (tgt - pos).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(c)
    sc.camera = c
    r = sc.render
    r.engine, sc.cycles.samples, sc.cycles.use_denoising = "CYCLES", samples, True
    sc.cycles.max_bounces, sc.cycles.sample_clamp_indirect = 3, 3
    sc.view_settings.view_transform, sc.view_settings.look = "Khronos PBR Neutral", "None"
    r.resolution_x, r.resolution_y = (int(k * scale) for k in res)
    r.filepath = path
    bpy.ops.render.render(write_still=True)
    backdrop(path)


def backdrop(path):
    """Same mottled grey as the concept boards."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage as nd
    im = Image.open(path).convert("RGBA")
    w, h = im.size
    y, x = np.mgrid[0:h, 0:w]
    n = nd.gaussian_filter(np.random.default_rng(3).normal(size=(h // 4 + 1, w // 4 + 1)), h / 60)
    n = np.kron(n / n.std(), np.ones((4, 4)))[:h, :w]
    g = 122 - 55 * (((x / w - .5) * 1.5) ** 2 + ((y / h - .45) * 1.3) ** 2) + 3 * nd.gaussian_filter(n, 4)
    a = np.asarray(im, float)
    k = a[..., 3:] / 255
    out = np.stack([g, g * .985, g * .955], -1) * (1 - k) + a[..., :3] * k
    f = a / 255 * k         # soft bloom round embers and lenses
    hot = np.clip(f[..., 0] - f[..., 2] - .62, 0, 1) * 2.2 * (f[..., 0] > .8)
    cold = np.clip(f[..., :3].min(-1) - .60, 0, 1) * (f[..., 2] - f[..., 0] > .10) * 2
    for m, c in ((hot, (255, 84, 14)), (cold, (120, 215, 240))):
        for r, q in ((w / 260, .55), (w / 70, .45)):
            out += nd.gaussian_filter(m, r)[..., None] * np.array(c) * q
    Image.fromarray(out.clip(0, 255).astype("uint8")).save(path)


def cast(who, M, action=False):
    if who in ("ram", "sergeant"):
        p = ram3d.build(M, who == "sergeant")
        turn(p, ram3d.pose_run() if action else ram3d.pose_stand())
        drop(p, .06 if action else 0)
    else:
        p = hopper3d.build(M, who == "alpha")
        turn(p, hopper3d.pose_stand())
        drop(p)
    return _lit(p)


def _lit(p):
    for o in p.values():
        o["lit"] = 1.0
    return p


def bounds(p):
    bpy.context.view_layer.update()
    q = [o.matrix_world @ Vector(c) for o in p.values() if o.type == "MESH" for c in o.bound_box]
    return (Vector(f(v[k] for v in q) for k in range(3)) for f in (min, max))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("views", nargs="*")
    ap.add_argument("--samples", type=int, default=32)
    ap.add_argument("--scale", type=float, default=1)
    a = ap.parse_args()
    out = os.path.abspath(a.outdir)
    for v in a.views or ["pair"] + [f"{w}_{k}" for w in ("ram", "hopper") for k in VIEWS]:
        t0 = time.time()
        sc = studio()
        M = materials()
        path = os.path.join(out, f"model_{v}.png")
        if v in ("pair", "leaders"):
            big = v == "leaders"
            r, h = cast("sergeant" if big else "ram", M, True), cast("alpha" if big else "hopper", M)
            r["root"].location.x, r["root"].rotation_euler[2] = (-1.45 if big else -1.12), math.radians(-24)
            h["root"].location.x, h["root"].rotation_euler[2] = (1.75 if big else 1.55), math.radians(180 + 24)
            tgt = Vector((.03, 0, 1.40 if big else 1.06))
            light(Vector((0, -1, 0)), tgt, 2.6)
            shoot(sc, path, Vector((.03, -11, 1.35)), tgt, 54 if big else 66, (2000, 1000), a.samples, a.scale)
        else:
            who, view = v.split("_")
            p = cast(who, M, view == "side")
            lo, hi = bounds(p)
            yaw = math.radians(VIEWS[view])
            d = Vector((math.cos(yaw), -math.sin(yaw), 0))
            tgt, size = (lo + hi) / 2, (hi - lo).length * .88
            if view == "head":
                tgt, size = (Vector((.22, 0, 1.70)), 1.28) if who in ("ram", "sergeant") else (Vector((.52, 0, .98)), .86)
            light(d, tgt, max(size * .75, .9))
            dist = size * 85 / 36
            shoot(sc, path, tgt + d * dist + Vector((0, 0, .10 * dist)), tgt, 85, (1200, 1000), a.samples, a.scale)
        print(v, sum(len(o.data.polygons) for o in bpy.data.objects if o.type == "MESH"), "faces", round(time.time() - t0, 1), "s", flush=True)
