"""Dust from every footfall, exhaust and sparks. All soft cards turned to the camera.

Footfalls are read from the finished animation, not guessed. Shots that open in
mid-charge get the dust of the steps before the cut, laid back along the run.
"""
import json
import math
import os
import random

import bpy
import numpy as np
from mathutils import Vector

import build_greybox as G
from build_greybox import FPS, RANGES, V_BRO, V_GRUNT, bake, camera
from look import SUN, Nodes
from motion_core import scale

SHOTS = [s for s in RANGES if s != "10_title" and RANGES[s][0] >= RANGES["04_sword"][0]]
SLOW = .30              # speed of time in shot 09
SEEN = {"05_track": "bro", "06_swarm": "gru", "08a_visor": "bro", "08b_jaws": "gru", "08c_blade": "bro", "08d_claw": "gru"}      # who the shot shows
WIND = Vector((-.35, .15, 0))


def puff_material():
    m = bpy.data.materials.new("dust")
    m.use_nodes = True
    m.node_tree.nodes.clear()
    n = Nodes(m.node_tree)

    def prop(name):
        q = n.new("Attribute", attribute_type="OBJECT", attribute_name=name)
        return q.outputs["Fac"]
    obj = n.new("TexCoord").outputs["Object"]
    geo = n.new("NewGeometry")
    sep, wsep = n.new("SeparateXYZ"), n.new("SeparateXYZ")
    n.put(sep.inputs[0], obj)
    n.put(wsep.inputs[0], geo.outputs["Position"])
    r = n.new("VectorMath", operation="LENGTH")
    n.put(r.inputs[0], obj)
    seed = n.new("CombineXYZ")
    n.put(seed.inputs[2], prop("seed"))
    billow = n.noise(n.vec("ADD", obj, seed.outputs[0]), 1.55, 5, .56)
    wisps = n.noise(n.vec("ADD", obj, seed.outputs[0]), 5.0, 3, .6)
    body = n.math("ADD", n.math("MULTIPLY", billow, .85), n.math("MULTIPLY", wisps, .22))
    # a ball of density, eaten away by the noise from the outside in
    dens = n.math("SUBTRACT", n.math("ADD", n.ramp(r.outputs["Value"], 1.0, .1), body), .62)
    a = n.math("MULTIPLY", n.ramp(dens, .04, .62), n.ramp(r.outputs["Value"], 1.0, .72))
    a = n.math("MULTIPLY", a, prop("dense"))
    a = n.math("MULTIPLY", a, n.ramp(wsep.outputs[2], -.02, .20))              # no hard line on the ground
    a = n.math("MULTIPLY", a, n.ramp(n.new("CameraData").outputs["View Distance"], .5, 2.2))
    # lit from behind: thin edges glow, thick middles and undersides stay dark
    ray = n.vec("SCALE", geo.outputs["Incoming"], -1.0)
    toward = n.math("POWER", n.math("MAXIMUM", n.dot(ray, tuple(SUN)), 0), 3)
    glow = n.math("MULTIPLY", n.ramp(n.math("ADD", n.math("MULTIPLY", sep.outputs[1], .55), wisps), .15, 1.0),
                  n.math("ADD", .62, n.math("MULTIPLY", toward, .55)))
    c = n.mix(glow, (.27, .185, .165), (1.28, .71, .45))
    c = n.mix(prop("smoke"), c, (.035, .032, .036))
    e, t, x, out = n.new("Emission"), n.new("BsdfTransparent"), n.new("MixShader"), n.new("OutputMaterial")
    n.put(e.inputs[0], c)
    n.put(x.inputs[0], a)
    L = m.node_tree.links
    L.new(t.outputs[0], x.inputs[1])
    L.new(e.outputs[0], x.inputs[2])
    L.new(x.outputs[0], out.inputs[0])
    return m


class Puff:
    """One soft ball of dust: grows fast, then slowly; drifts, rises and thins out."""

    def __init__(self, shot, born, life, at, r0, r1, dense, push=(0, 0, 0), smoke=0.0):
        self.shot, self.born, self.life, self.at, self.r0, self.r1 = shot, born, life, Vector(at), r0, r1
        self.dense, self.push, self.smoke = dense, Vector(push), smoke

    def state(self, f):
        """Centre, radius and density on frame f, or None."""
        a, b = RANGES[self.shot]
        rate = SLOW if self.shot == "09_leap" else 1
        t = (a - self.born if self.born < a else 0) + (f - max(a, self.born)) * rate       # frames of age
        if not (a <= f <= b and f >= self.born and 0 <= t < self.life):
            return None
        u, s = t / self.life, t / FPS
        r = self.r0 + (self.r1 - self.r0) * (1 - (1 - u) ** 2.6)
        d = self.dense * min(1, (t + 1) / 2.5) * (1 - u) ** 1.1
        go = self.push * (1 - math.exp(-3.2 * s)) / 3.2 + WIND * s
        return self.at + go + Vector((0, 0, r * .46)), r, d


def footfalls(cast):
    """[(shot, frame, side, i, position)] where a foot comes down, read from the baked scene."""
    sc = bpy.context.scene
    feet = []
    for side, i, parts in cast:
        for s in "LR":
            o = parts["foot" + s]
            v = np.array([p.co for p in o.data.vertices])
            v = v[np.argsort(v[:, 2])[:40]]
            feet.append((side, i, o, np.c_[v, np.ones(len(v))]))
    out = []
    for shot in SHOTS:
        a, b = RANGES[shot]
        was = {}
        for f in range(a, b + 1):
            sc.frame_set(f)
            for k, (side, i, o, v) in enumerate(feet):
                w = (np.array(o.matrix_world) @ v.T).T
                low = bool(w[:, 2].min() < (.03 if side == "bro" else .05))
                if low and was.get(k) is False:
                    out.append((shot, f, side, i, Vector(w[:, :3].mean(0))))
                elif not low and was.get(k):           # kicked off
                    out.append((shot, f, side + " off", i, Vector(w[:, :3].mean(0))))
                was[k] = low
    return out


def raise_dust(cast):
    R = random.Random(11)
    puffs = []

    def step(shot, f, side, i, p):
        off, bro = side.endswith("off"), side.startswith("bro")
        k = scale("bro" if bro else "gru", i) * R.uniform(.85, 1.15)
        way = 1 if bro else -1
        if bro:
            for _ in range(1 if off else 2):
                puffs.append(Puff(shot, f, R.uniform(34, 56), (p.x + R.uniform(-.2, .2) - way * .25, p.y + R.uniform(-.15, .15), 0), .30 * k, R.uniform(1.1, 1.9) * k,
                                  R.uniform(.75, .98), (-way * R.uniform(.4, 1.5) * (1.6 if off else 1), R.uniform(-.7, .7), .35)))
        else:
            puffs.append(Puff(shot, f, R.uniform(26, 42), (p.x, p.y, 0), .20 * k, R.uniform(.7, 1.3) * k,
                              R.uniform(.62, .85) * (1.15 if off else .85), (-way * R.uniform(.5, 2.2), R.uniform(-.5, .5), .5)))

    falls = footfalls(cast)
    with open(os.path.join(G.HERE, "cues.json"), "w") as out:       # for sound.py
        json.dump([[shot, f, side, i, *(round(v, 2) for v in p)] for shot, f, side, i, p in falls], out)
    falls = [e for e in falls if e[2][:3] in SEEN.get(e[0], ("bro", "gru"))]
    for e in falls:
        step(*e)
    for shot in SHOTS:                     # what was kicked up before the cut
        if shot == "04_sword":
            continue
        a, b = RANGES[shot]
        first = {}
        for _, f, side, i, p in (e for e in falls if e[0] == shot):
            first.setdefault((side, i, round(p.y, 1)), (f, p))
        for (side, i, _), (f, p) in first.items():
            bro = side.startswith("bro")
            period = 16 if bro else 15
            stride = (V_BRO if bro else -V_GRUNT) * period / FPS
            slow = SLOW if shot == "09_leap" else 1
            for n in range(1, 4):
                g = a + (f - a) * slow - period * n
                if g < a:
                    step(shot, g, side, i, p - Vector((stride * n, 0, 0)))
        # the squads drag a rolling bank of dust behind them
        t0 = RANGES["08a_visor"][0] if shot.startswith("08") else a
        for side, n, v in (("bro", 5, V_BRO), ("gru", 10, -V_GRUNT)):
            if side not in SEEN.get(shot, ("bro", "gru")):
                continue
            for i in range(n):
                for f in range(a - 44, b + 1, 7 if side == "bro" else 11):
                    x, y, *_ = G.stage(side, i, max(a, min(b, f)))
                    slow = SLOW if shot == "09_leap" else 1
                    x += v * slow * (f - max(a, min(b, f))) / FPS / (slow if f < a else 1)
                    if shot == "06_swarm" and side == "gru" and x < 7.5:
                        continue           # keep the lens clear
                    puffs.append(Puff(shot, f + R.uniform(-3, 3), R.uniform(44, 64), (x - math.copysign(.9, v), y + R.uniform(-.6, .9), -.1),
                                      .8, R.uniform(2.2, 4.2) * (1 if side == "bro" else .7), R.uniform(.55, .85), (v * .18, R.uniform(-.3, .3), .25)))
    # the Sergeant's motor coughs as it catches, then smokes
    sc = bpy.context.scene
    saw = cast[0][2]["weapon"]
    a, b = RANGES["04_sword"]
    for f in [*range(a + 7, a + 11), *range(a + 13, b, 2)]:
        sc.frame_set(f)
        p = saw.matrix_world @ Vector((.18, 0, .33))
        big = 1.5 if f in (a + 8, a + 14, a + 16) else 1
        puffs.append(Puff("04_sword", f, R.uniform(12, 20), (p.x, p.y, p.z), .05, R.uniform(.22, .36) * big, .34 * big, (-1.2, .2, 1.6), .8))
    return puffs


def cards(puffs, mat):
    """Bake puffs onto as few cards as possible: a card starts a new puff once the last one is gone."""
    me = bpy.data.meshes.new("Dust")
    me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    me.materials.append(mat)
    views = {}
    for s in SHOTS:
        a, b = RANGES[s]
        t0 = RANGES["08a_visor"][0] if s.startswith("08") else a
        for f in range(a, b + 1):
            c, tgt, _ = camera(s, (f - t0) / FPS, (f - a) / (b - a))
            views[f] = (Vector(tgt) - Vector(c)).to_track_quat("-Z", "Y")
    R = random.Random(5)
    lanes = []
    for p in sorted(puffs, key=lambda p: max(p.born, RANGES[p.shot][0])):
        a, b = RANGES[p.shot]
        life = [(f, q) for f in range(max(a, math.ceil(p.born)), b + 1) if (q := p.state(f))]
        if not life:
            continue
        lane = next((q for q in lanes if q[-1][1][-1][0] < life[0][0] - 1), None)
        if lane is None:
            lanes.append(lane := [])
        lane.append((p, life))
    for n, lane in enumerate(lanes):
        ob = bpy.data.objects.new(f"Dust.{n:03d}", me)
        bpy.context.scene.collection.objects.link(ob)
        for k in ("visible_shadow", "visible_diffuse", "visible_glossy", "visible_transmission"):
            setattr(ob, k, False)
        fr, loc, rot, size, dense, seed, smoke = [], [], [], [], [], [], []

        def add(f, at, q, r, d, s, m):
            fr.append(f), loc.append(tuple(at)), rot.append(tuple(q)), size.append((r,) * 3), dense.append(d), seed.append(s), smoke.append(m)
        for p, life in lane:
            s = R.uniform(0, 60)
            if life[0][0] > 1 and (not fr or fr[-1] < life[0][0] - 1):
                add(life[0][0] - 1, life[0][1][0], (1, 0, 0, 0), 1e-4, 0, s, p.smoke)
            for f, (at, r, d) in life:
                add(f, at, views[f], r, d, s + (f - life[0][0]) * .012, p.smoke)
            add(life[-1][0] + 1, life[-1][1][0], (1, 0, 0, 0), 1e-4, 0, s, p.smoke)
        ob.rotation_mode = "QUATERNION"
        bake(ob, "location", fr, loc)
        bake(ob, "rotation_quaternion", fr, rot)
        bake(ob, "scale", fr, size)
        for name, row in (("dense", dense), ("seed", seed), ("smoke", smoke)):
            ob[name] = 0.0
            fc = ob.animation_data.action.fcurve_ensure_for_datablock(ob, f'["{name}"]')
            fc.keyframe_points.add(len(fr))
            fc.keyframe_points.foreach_set("co", [v for p in zip(fr, row) for v in p])
            for k in fc.keyframe_points:
                k.interpolation = "CONSTANT"
            fc.update()
    return len(lanes)


def sparks(cast):
    """Struck where the saw bites the Alpha's blade, thrown off along the chain."""
    m = bpy.data.materials.new("spark hot")
    m.use_nodes = True
    n = Nodes(m.node_tree)
    m.node_tree.nodes.clear()
    e, out = n.new("Emission"), n.new("OutputMaterial")
    e.inputs[0].default_value, e.inputs[1].default_value = (1, .52, .16, 1), 9
    m.node_tree.links.new(e.outputs[0], out.inputs[0])
    me = bpy.data.meshes.new("Spark hot")
    me.from_pydata([(-1, 0, 0), (0, .5, 0), (0, 0, .5), (0, -.5, 0), (0, 0, -.5), (.35, 0, 0)], [],
                   [(0, 2, 1), (0, 3, 2), (0, 4, 3), (0, 1, 4), (5, 1, 2), (5, 2, 3), (5, 3, 4), (5, 4, 1)])
    me.materials.append(m)
    sc = bpy.context.scene
    saw = next(p for s, i, p in cast if s == "bro" and i == 0)["weapon"]
    claw = next(p for s, i, p in cast if s == "gru" and i == 0)["clawL"]
    R, end = random.Random(2), RANGES["09_leap"][1]

    def pts(o, step):
        v = np.array([p.co for p in o.data.vertices])[::step]
        return (np.array(o.matrix_world) @ np.c_[v, np.ones(len(v))].T).T[:, :3]
    for f0 in range(end - 4, end + 1):
        sc.frame_set(f0)
        A, B = pts(claw, 7), pts(saw, 5)
        d = ((A[:, None] - B[None]) ** 2).sum(2)
        near = Vector((A[np.unravel_index(d.argmin(), d.shape)[0]]))
        out_ = (saw.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
        for _ in range(60 if f0 == end - 4 else 40):
            v = (out_ * R.uniform(-15, 7) + Vector((R.gauss(0, 3), R.gauss(-2, 3), R.gauss(1.0, 4.5)))) * R.uniform(.35, 1)
            ob = bpy.data.objects.new("Spark hot", me)
            sc.collection.objects.link(ob)
            ob.visible_shadow = False
            hit = near + out_ * R.uniform(-.28, .28) + v.normalized() * R.uniform(0, .25)
            fr, loc, rot, size = [f0 - 1], [tuple(hit)], [(0, 0, 0)], [(1e-4,) * 3]
            thick = R.uniform(.005, .011)
            for f in range(f0, end + 1):
                t = (f - f0 + R.uniform(.05, .95) * (f == f0)) / FPS * .8
                go = v + Vector((0, 0, -9.8 * t * .5))
                now = v + Vector((0, 0, -9.8 * t))
                fr.append(f), loc.append(tuple(hit + go * t)), rot.append(tuple(now.to_track_quat("X", "Z").to_euler()))
                size.append((min(.26, .022 * now.length), thick, thick))
            fr.append(end + 1), loc.append(loc[-1]), rot.append(rot[-1]), size.append((1e-4,) * 3)
            bake(ob, "location", fr, loc)
            bake(ob, "rotation_euler", fr, rot)
            bake(ob, "scale", fr, size)


def animate(cast):
    n = cards(raise_dust(cast), puff_material())
    sparks(cast)
    print("dust cards", n)
