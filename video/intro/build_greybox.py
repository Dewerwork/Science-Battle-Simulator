"""Grey-box (blocking) scene for the simulator intro video.

    python build_greybox.py [--designs] out/greybox.blend

Needs the `bpy` package. Everything is built from boxes. One continuous
timeline, one camera per shot, cameras switched by timeline markers.
Timing lives in SHOTS; staging lives in stage(); framing lives in camera().

World: beacon at the origin, metres, +X is screen right, cameras stay on the
-Y side. Brothers always travel +X, Grunts always travel -X.
"""
import math
import os
import random
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 24
# name, length in frames
SHOTS = [
    ("01_wide", 72), ("02_brothers", 48), ("03_grunts", 48), ("04_sword", 36),
    ("05_track", 60), ("06_swarm", 48), ("07_top", 36),
    ("08a_visor", 9), ("08b_jaws", 9), ("08c_blade", 9), ("08d_claw", 9),
    ("09_leap", 24), ("10_title", 72),
]
IDLE = 13.0            # distance of each squad from the beacon at the start
V_BRO, V_GRUNT = 5.5, 8.0
STEP_BRO, STEP_GRUNT = 1.5, 2.6   # run cycles per second
TITLE_Y = -4000.0         # clear of the salt flat

# formation offsets: (metres behind the leader, sideways)
BRO_FORM = [(0, 0), (1.5, 1.3), (1.9, -1.2), (3.3, .3), (3.7, 2.2)]
GRUNT_FORM = [(0, 0), (1.3, -1.4), (1.6, 1.3), (2.6, -2.7), (2.8, 1.0),
              (3.2, 2.5), (4.2, -1.4), (4.6, 1.7), (5.4, -2.9), (5.8, -.1)]


def ranges():
    out, f = {}, 1
    for name, n in SHOTS:
        out[name] = (f, f + n - 1)
        f += n
    return out, f - 1


RANGES, LAST = ranges()
CUTS = {a for a, _ in RANGES.values()}


def smooth(a, b, x):
    x = min(1, max(0, (x - a) / (b - a)))
    return x * x * (3 - 2 * x)


# ---------------------------------------------------------------- building
def material(name, col, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = (*col, 1)
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    n = nt.nodes.new("ShaderNodeEmission" if emit else "ShaderNodeBsdfDiffuse")
    n.inputs["Color"].default_value = (*col, 1)
    if emit:
        n.inputs["Strength"].default_value = emit
    nt.links.new(n.outputs[0], out.inputs["Surface"])
    return m


def box(name, center, size, mat, parent=None, pivot=(0, 0, 0), taper=1.0):
    """Box whose origin is its joint. taper shrinks the far +X end."""
    cx, cy, cz = center
    sx, sy, sz = (s / 2 for s in size)
    v = []
    for x in (-1, 1):
        t = taper if x > 0 else 1
        for y in (-1, 1):
            for z in (-1, 1):
                v.append((cx + x * sx, cy + y * sy * t, cz + z * sz * t))
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], faces)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.location = pivot
    ob.parent = parent
    bpy.context.scene.collection.objects.link(ob)
    return ob


def empty(name):
    ob = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def build_brother(i, M):
    lead = i == 0
    n = "Sergeant" if lead else f"Brother{i}"
    r = empty(n)
    r.scale = (1.08,) * 3 if lead else (1, 1, 1)
    p = {"root": r}

    def add(key, par, piv, cen, size, mat="bro", **k):
        p[key] = box(f"{n}.{key}", cen, size, M[mat], p[par], piv, **k)
    add("hip", "root", (0, 0, 1.1), (0, 0, 0), (.4, .55, .25), "bro_d")
    add("torso", "hip", (0, 0, .1), (0, 0, .35), (.55, .8, .7))
    add("pack", "torso", (0, 0, 0), (-.42, 0, .4), (.3, .6, .6), "bro_d")
    add("head", "torso", (.05, 0, .72), (0, 0, .17), (.34, .3, .36))
    add("visor", "head", (.17, 0, .2), (0, 0, 0), (.05, .27, .08), "visor")
    for s, y in (("L", 1), ("R", -1)):
        add("pad" + s, "torso", (0, y * .55, .62), (0, 0, 0), (.5, .35, .35))
        add("uarm" + s, "torso", (0, y * .55, .55), (0, 0, -.2), (.2, .2, .42), "bro_d")
        add("farm" + s, "uarm" + s, (0, 0, -.4), (0, 0, -.2), (.24, .22, .42))
        add("thigh" + s, "hip", (0, y * .2, -.05), (0, 0, -.25), (.28, .26, .52), "bro_d")
        add("shin" + s, "thigh" + s, (0, 0, -.52), (0, 0, -.25), (.26, .25, .5))
        add("foot" + s, "shin" + s, (0, 0, -.47), (.08, 0, 0), (.4, .24, .12), "bro_d")
    if lead:
        add("weapon", "farmR", (0, 0, -.42), (.85, 0, 0), (1.5, .09, .26), "steel", taper=.75)
        add("grip", "weapon", (0, 0, 0), (0, 0, 0), (.3, .14, .2), "bro_d")
        add("crest", "head", (0, 0, .42), (-.02, 0, 0), (.4, .06, .18), "bro_d")
    else:
        add("weapon", "farmR", (0, 0, -.42), (.5, 0, 0), (.95, .05, .13), "steel", taper=.5)
    add("pistol", "farmL", (0, 0, -.42), (.15, 0, 0), (.42, .08, .14), "steel")
    return p


def build_grunt(i, M):
    lead = i == 0
    n = "Alpha" if lead else f"Grunt{i}"
    r = empty(n)
    r.scale = (1.4,) * 3 if lead else (random.uniform(.92, 1.08),) * 3
    p = {"root": r}

    def add(key, par, piv, cen, size, mat="gru", **k):
        p[key] = box(f"{n}.{key}", cen, size, M[mat], p[par], piv, **k)
    add("body", "root", (0, 0, .8), (0, 0, 0), (1.0, .4, .4))
    add("seam", "body", (0, 0, 0), (0, 0, 0), (.7, .425, .07), "glow")
    add("spine", "body", (0, 0, 0), (0, 0, .2), (.8, .07, .06), "glow")
    add("head", "body", (.5, 0, .15), (.25, 0, .05), (.55, .28, .2), taper=.6)
    add("eye", "head", (0, 0, 0), (.22, 0, .09), (.1, .27, .04), "glow")
    add("jaw", "head", (.05, 0, -.07), (.2, 0, -.04), (.45, .22, .08), "gru_d", taper=.6)
    if lead:   # broken crest: a stump on one side, a whole horn on the other
        add("crestL", "head", (0, .1, .12), (-.12, 0, .06), (.25, .06, .16), "gru_d")
        add("crestR", "head", (0, -.1, .12), (-.35, 0, .12), (.8, .06, .2), "gru_d")
    else:
        add("crest", "head", (0, 0, .12), (-.25, 0, .06), (.6, .06, .16), "gru_d")
    k = 1.35 if lead else 1.0
    for s, y in (("L", 1), ("R", -1)):
        add("uarm" + s, "body", (.35, y * .26, .08), (0, 0, .2), (.12, .1, .45), "gru_d")
        add("claw" + s, "uarm" + s, (0, 0, .42), (.35 * k, 0, 0), (.75 * k, .05, .15 * k), "steel", taper=.15)
        add("thigh" + s, "body", (-.32, y * .25, -.02), (0, 0, -.2), (.22, .15, .45))
        add("shin" + s, "thigh" + s, (0, 0, -.4), (0, 0, -.19), (.12, .1, .42), "gru_d")
        add("fleg" + s, "body", (.3, y * .22, -.08), (0, 0, -.17), (.13, .12, .38))
        add("fshin" + s, "fleg" + s, (0, 0, -.35), (0, 0, -.17), (.09, .08, .38), "gru_d")
    add("tail", "body", (-.48, 0, .05), (-.45, 0, 0), (.9, .1, .1), "gru_d")
    return p


# ---------------------------------------------------------------- posing
# Rotations are about local Y. Positive swings a hanging limb backwards.
def bro_run(ph, amt=1.0, lead=False):
    a = {"torso": .28 * amt, "head": -.2 * amt, "z": .10 * amt * abs(math.sin(ph))}
    for s, o in (("L", 0), ("R", math.pi)):
        q = ph + o
        a["thigh" + s] = -.75 * amt * math.sin(q) - .15 * amt
        a["shin" + s] = amt * (.25 + 1.25 * max(0, math.cos(q)))
        a["uarm" + s] = .6 * amt * math.sin(q)
        a["farm" + s] = -.35 - .85 * amt
    if lead:   # sword carried up and forward rather than pumped
        a["uarmR"] = .35 * amt + .25 * amt * math.sin(ph + math.pi)
        a["weapon"] = -.15 * amt
    return a


def bro_idle(t, i):
    b = .02 * math.sin(t * 1.6 + i)
    return {"torso": .04 + b, "head": -b, "z": 0, "thighL": -.12, "shinL": .12, "thighR": .12,
            "shinR": .06, "uarmL": .05, "farmL": -.35, "uarmR": .05, "farmR": -.4, "weapon": .35}


def grunt_run(ph):
    a = {"body": .12 * math.sin(ph + .6), "head": -.12 * math.sin(ph + .6),
         "z": .14 * max(0, math.sin(ph)), "jaw": .35 + .15 * math.sin(ph * .5),
         "tail": .25 * math.sin(ph + 2)}
    for s, o in (("L", 0), ("R", .7)):
        q = ph + o
        a["thigh" + s] = -.9 * math.sin(q)
        a["shin" + s] = .3 + 1.0 * max(0, math.cos(q))
        a["fleg" + s] = -.9 * math.sin(q + 2.4)
        a["fshin" + s] = -.2 + .9 * max(0, math.cos(q + 2.4))
        a["uarm" + s] = -.35 + .2 * math.sin(q)
        a["claw" + s] = .25 + .2 * math.sin(q + 1)
    return a


def plant(a, up, low, hip, body, lift, l1, l2, x):
    """Bend a two-bone leg so its foot sits on the ground at x."""
    hx = hip[0] * math.cos(body) + hip[1] * math.sin(body)
    hz = .8 + lift + hip[1] * math.cos(body) - hip[0] * math.sin(body)
    dx, dz = x - hx, hz - .015
    d = min(math.hypot(dx, dz), l1 + l2 - .002)
    knee = math.pi - math.acos((l1 * l1 + l2 * l2 - d * d) / (2 * l1 * l2))
    off = math.acos((l1 * l1 + d * d - l2 * l2) / (2 * l1 * d))
    a[up], a[low] = -math.atan2(dx, dz) - off - body, knee


def grunt_idle(t, i, rise=0.0):
    tw = .05 * math.sin(t * 7 + i * 2.1) * (math.sin(t * 1.3 + i) > .2)
    a = {"body": -.55 * rise + tw, "head": .35 * rise - tw, "z": -.28 + .3 * rise,
         "jaw": .1 + .6 * rise, "tail": .3 * rise}
    for s in "LR":
        a["thigh" + s] = -.75 + .95 * rise
        a["shin" + s] = 1.35 - .95 * rise
        a["fleg" + s] = -.6 - .3 * rise
        a["fshin" + s] = 1.0 - .2 * rise
        a["uarm" + s] = -.9 + .8 * rise
        a["claw" + s] = 1.0 - 1.1 * rise
        lift = a["z"] / (1.4 if i == 0 else 1)
        plant(a, "thigh" + s, "shin" + s, (-.32, -.02), a["body"], lift, .4, .38, -.34)
        f = {}
        plant(f, "f", "s", (.3, -.08), a["body"], lift, .35, .345, .30)
        a["fleg" + s] = f["f"] * (1 - rise) + a["fleg" + s] * rise
        a["fshin" + s] = f["s"] * (1 - rise) + a["fshin" + s] * rise
    return a


def sgt_leap(u):
    return {"torso": -.10 + .22 * u, "head": .05, "z": 0, "thighR": -1.25, "shinR": 1.35,
            "thighL": .5, "shinL": .9, "uarmL": .9, "farmL": -.7,
            "uarmR": -2.7 + .8 * u, "farmR": -.5 + .2 * u, "weapon": .9 + .74 * u}


def alpha_leap(u):
    a = {"body": -.45 + .15 * u, "head": .25, "z": 0, "jaw": .85, "tail": -.2}
    for s in "LR":
        a["thigh" + s] = .9
        a["shin" + s] = .4
        a["fleg" + s] = -1.1
        a["fshin" + s] = .9
        a["uarm" + s] = -.1 + .55 * u
        a["claw" + s] = -.35 + .45 * u
    return a


def stage(side, i, f):
    """(x, y, z, pitch, joint angles) of one character on frame f."""
    shot = next(s for s, (a, b) in RANGES.items() if a <= f <= b)
    a0, _ = RANGES[shot]
    t = (f - a0) / FPS
    T = f / FPS
    bro = side == "bro"
    back, y = (BRO_FORM if bro else GRUNT_FORM)[i]
    sign = -1 if bro else 1
    lead = i == 0
    if bro:
        cyc = 2 * math.pi * STEP_BRO
        run = lambda time: bro_run(cyc * time + .12 * i, 1, lead)
    else:
        cyc = 2 * math.pi * STEP_GRUNT * (1 + .06 * math.sin(i * 5.3))
        run = lambda time: grunt_run(cyc * time + i * 1.9)
    x_idle = sign * (IDLE + back)

    if shot in ("01_wide", "02_brothers", "03_grunts"):
        if bro:
            return x_idle, y, 0, 0, bro_idle(T, i)
        rise = 0
        if shot == "03_grunts" and lead:
            rise = smooth(.75, 1.55, t)
        return x_idle, y, 0, 0, grunt_idle(T, i, rise)
    if shot == "04_sword":
        if not bro:
            return x_idle, y, 0, 0, grunt_idle(T, i, 1 if lead else 0)
        go = smooth(.7, 1.3, t)
        idle, r = bro_idle(T, i), bro_run(cyc * max(0, t - .7) * .7, 1, lead)
        pose = {k: idle.get(k, 0) * (1 - go) + r.get(k, 0) * go for k in {*idle, *r}}
        if lead:   # lifts the sword into frame, then it shakes as it revs
            lift = smooth(0, .35, t) * (1 - .5 * go)
            pose["farmR"] -= .75 * lift
            pose["weapon"] = pose.get("weapon", 0) + .2 * lift + .035 * math.sin(f * 2.4) * smooth(.3, .5, t)
        d = max(0, t - .7)
        return x_idle + 2.6 * d * d, y, 0, 0, pose
    if shot == "05_track":
        x = (-20 + V_BRO * t - back) if bro else (24 - V_GRUNT * t + back)
        return x, y, 0, 0, run(t)
    if shot == "06_swarm":
        if bro:
            return -14 + V_BRO * t - back, y, 0, 0, run(t)
        x = 15.3 - V_GRUNT * t + back
        z, pitch = 0, 0
        if abs(y) < .5:   # these two jump the camera
            u = (10 - x) / 8
            if 0 < u < 1:
                z, pitch = 1.7 * 4 * u * (1 - u), -.5 + u
        return x, y, z, pitch, run(t)
    if shot == "07_top":
        x = (-10.6 + V_BRO * t - back) if bro else (14.2 - V_GRUNT * t + back)
        return x, y, 0, 0, run(t)
    if shot.startswith("08"):
        t = (f - RANGES["08a_visor"][0]) / FPS
        x = (-13 + V_BRO * t - back) if bro else (17 - V_GRUNT * t + back)
        pose = run(t)
        if shot == "08b_jaws" and not bro and lead:
            pose["jaw"] = .15 + .9 * smooth(0, .25, t - 9 / FPS)
        return x, y, 0, 0, pose
    # 09 (slow motion); 10 holds the last pose, out of sight
    n = RANGES["09_leap"][1] - RANGES["09_leap"][0]
    u = min(1, (f - RANGES["09_leap"][0]) / n)
    if lead:
        gap = 1 - u
        if bro:
            return -1.62 - .75 * gap, y, .75 + .25 * math.sin(u * 1.5), 0, sgt_leap(u)
        return 1.95 + 1.0 * gap, y - .22, 1.2 + .3 * math.sin(u * 1.5), 0, alpha_leap(u)
    slow = u * n / FPS * .3
    x = (-3.2 + V_BRO * slow - back) if bro else (3.6 - V_GRUNT * slow + back)
    return x, y, 0, 0, run(slow + i * .1)


# ---------------------------------------------------------------- cameras
def camera(shot, t, u):
    """(position, target, lens in mm, roll) for a shot, t seconds, u 0..1."""
    e = smooth(0, 1, u)
    if shot == "01_wide":
        return (0, -37 + 5 * u, 2.4 - .5 * u), (0, 0, 4.6), 28
    if shot == "02_brothers":
        return (-9.6 - .3 * u, -2.9 + .3 * u, .45), (-14.2 + .5 * e, .35 - .2 * e, 1.65), 26
    if shot == "03_grunts":
        return (-6, -6.0, 1.0), (14.6 - .7 * e, .0, .95 + .3 * e), 105
    if shot == "04_sword":
        k = 1.5 * max(0, t - .7) ** 2
        return (-11.0 + k, -2.6, 1.25), (-12.15 + k, -.3, 1.45), 32
    if shot == "05_track":
        x = -20 + V_BRO * t
        return (x + .6 - 1.4 * u, -6.2, .95), (x - 1.6 + .6 * u, 0, 1.25), 32
    if shot == "06_swarm":
        return (6, -.35, .3), (15, -.05, .95 + 1.2 * smooth(.35, .6, u)), 20
    if shot == "07_top":
        return (0, -.02, 24 - 7 * u), (0, 0, 0), 32
    bx = -13 + V_BRO * t
    gx = 17 - V_GRUNT * t
    if shot == "08a_visor":
        return (bx + 1.75, -.75, 1.95), (bx + .45, 0, 2.12), 45
    if shot == "08b_jaws":
        return (gx - 2.9, -.9, 1.0), (gx - 1.15, 0, 1.35), 42
    if shot == "08c_blade":
        return (bx + 1.7, -2.4, 1.45), (bx + 1.0, -.55, 1.5), 40
    if shot == "08d_claw":
        return (gx - 2.3, -2.2, 1.7), (gx - .8, -.4, 1.75), 40
    if shot == "09_leap":
        return (0, -8.0 + .8 * u, 1.3), (0, 0, 2.35), 32
    return (0, TITLE_Y - 10, 0), (0, TITLE_Y, 0), 50


# ---------------------------------------------------------------- keyframes
def bake(ob, path, frames, rows):
    """Write one key per frame. rows is a list of vectors."""
    if ob.animation_data is None:
        ob.animation_data_create()
    ad = ob.animation_data
    if ad.action is None:
        ad.action = bpy.data.actions.new(ob.name)
    for ch in range(len(rows[0])):
        col = [r[ch] for r in rows]
        if path == "rotation_euler":        # shortest way round, so motion blur never spins a joint
            for k in range(1, len(col)):
                if frames[k] not in CUTS:
                    col[k] -= math.tau * round((col[k] - col[k - 1]) / math.tau)
        if ch and max(col) - min(col) < 1e-6 and abs(col[0] - getattr(ob, path)[ch]) < 1e-6:
            continue
        fc = ad.action.fcurve_ensure_for_datablock(ob, path, index=ch)
        fc.keyframe_points.add(len(frames))
        fc.keyframe_points.foreach_set("co", [v for p in zip(frames, col) for v in p])
        for k in fc.keyframe_points:
            k.interpolation = "CONSTANT" if k.co[0] + 1 in CUTS else "LINEAR"     # hard cuts between shots
        fc.update()


def reveal(ob, on_frames):
    """Scale an object between nothing and full size: on_frames(f) -> 0..1."""
    fr = list(range(1, LAST + 1))
    bake(ob, "scale", fr, [(max(1e-4, on_frames(f)),) * 3 for f in fr])


def act(side, i, parts, motion, frames):
    """Bake one designed figure: place from stage(), pose from motion.py."""
    root = parts["root"]
    root.scale = (motion.scale(side, i),) * 3
    face = 0 if side == "bro" else math.pi
    st = [(stage(side, i, f)[:4], motion.pose(side, i, f)) for f in frames]
    v3 = lambda q: q if isinstance(q, tuple) else (0, q, 0)
    rows = []
    for ((x, y, z, _), (lift, a)), f in zip(st, frames):
        (dx, dy, dz), (sx, sy, sz) = motion.cheat(side, i, f), a.get("root@loc", (0, 0, 0))
        rows.append((x + dx + sx, y + dy + sy, z + lift + dz + sz))
    bake(root, "location", frames, rows)
    bake(root, "rotation_euler", frames, [(r, p, w + face) for r, p, w in (v3(a.get("root", 0)) for _, (_, a) in st)])
    for key, ob in parts.items():
        if key == "root":
            continue
        bake(ob, "rotation_euler", frames, [v3(a.get(key, 0)) for _, (_, a) in st])
        if any(key + "@loc" in a for _, (_, a) in st):
            rest = tuple(ob.location)
            bake(ob, "location", frames, [tuple(r + d for r, d in zip(rest, a.get(key + "@loc", (0, 0, 0)))) for _, (_, a) in st])
        if side == "bro":     # visors light one by one, the Sergeant last
            on = RANGES["02_brothers"][0] + [35, 9, 15, 21, 27][i]
        else:                 # embers come up in shot 3, the Alpha's last
            on = RANGES["03_grunts"][0] + (17 if i == 0 else 1 + i)
        ob["lit"] = 0.0
        ob.keyframe_insert('["lit"]', frame=1)
        ob["lit"] = 1.0
        ob.keyframe_insert('["lit"]', frame=on)
        for layer in ob.animation_data.action.layers:
            for bag in layer.strips[0].channelbags:
                for fc in bag.fcurves:
                    if "lit" in fc.data_path:
                        for k in fc.keyframe_points:
                            k.interpolation = "CONSTANT"


# ---------------------------------------------------------------- scene
def plain_set(sc, M):
    """Grey-box surroundings: boxes, flat sky, one sun."""
    box("Ground", (0, 0, -.5), (600, 600, 1), M["ground"])
    box("Beacon.pole", (0, 0, .55), (.18, .18, 1.1), M["wreck"])
    box("Beacon.base", (0, 0, .1), (.8, .8, .2), M["wreck"])
    for x, y, sx, sz, rot in ((-46, 75, 26, 9, .12), (38, 95, 34, 13, -.16), (78, 80, 14, 7, .3), (-100, 110, 30, 16, -.1)):
        w = box("Wreck", (0, 0, 0), (sx, 10, sz), M["wreck"], pivot=(x, y, sz * .3), taper=.55)
        w.rotation_euler = (0, rot, .3)
    for _ in range(150):
        x, y = random.uniform(-45, 45), random.choice((random.uniform(4.5, 40), random.uniform(-4.6, -3.6)))
        s = random.uniform(.15, .5) * (.45 if y < 0 else 1)
        r = box("Rock", (0, 0, 0), (s * 1.6, s, s * .7), M["rock"], pivot=(x, y, 0), taper=.6)
        r.rotation_euler = (0, 0, random.uniform(0, 6))

    bpy.ops.mesh.primitive_circle_add(vertices=48, radius=16, fill_type="NGON",
                                      location=(6, 280, 17), rotation=(math.pi / 2, 0, 0))
    bpy.context.object.name = "Sun disc"
    bpy.context.object.data.materials.append(M["sun"])
    li = bpy.data.lights.new("Sun", "SUN")
    li.energy, li.color, li.angle = 3.2, (1, .8, .62), .05
    s = bpy.data.objects.new("Sun", li)
    s.rotation_euler = Vector((-.45, -1, -.42)).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(s)
    w = bpy.data.worlds.new("Sky")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (.50, .47, .46, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = .9
    w.color = (.50, .47, .46)
    sc.world = w


def build(designs=False):
    """designs=True swaps the box figures for the Ram and the Hopper."""
    global BRO_FORM, GRUNT_FORM
    random.seed(7)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = FPS
    sc.frame_start, sc.frame_end = 1, LAST
    sc.view_settings.view_transform = "Standard"

    frames = list(range(1, LAST + 1))
    M = {
        "ground": material("ground", (.42, .40, .38)),
        "rock": material("rock", (.30, .29, .28)),
        "wreck": material("wreck", (.20, .20, .21)),
        "bro": material("brothers", (.10, .36, .38)), "bro_d": material("brothers dark", (.06, .18, .19)),
        "gru": material("grunts", (.30, .13, .08)), "gru_d": material("grunts dark", (.15, .07, .05)),
        "steel": material("weapon", (.62, .62, .62)),
        "visor": material("visor", (.65, .95, 1), 4), "glow": material("glow", (1, .35, .08), 3),
        "lamp": material("beacon", (1, 1, .85), 8), "sun": material("sun", (1, .55, .25), 1),
    }
    lamp = box("Beacon.lamp", (0, 0, 0), (.3, .3, .3), M["lamp"], pivot=(0, 0, 1.25))
    if designs:
        import look
        look.dress(sc, M, box)
    else:
        plain_set(sc, M)

    # beacon: one short blink a second
    reveal(lamp, lambda f: 1 if (f - 1) % 24 < 9 else .25)

    # characters
    make_b, make_g, MC = build_brother, build_grunt, M
    if designs:
        import hopper3d
        import motion
        import ram3d
        import show_models
        sys.modules["build_greybox"].BRO_FORM = BRO_FORM = motion.BRO_FORM
        sys.modules["build_greybox"].GRUNT_FORM = GRUNT_FORM = motion.GRUNT_FORM
        MC = show_models.materials(quick=True)
        first = {}          # copies share meshes with the first of their kind

        def make_b(i, M):
            p = ram3d.build(M, i == 0, (0, 1, 2, 4, 5)[i], f"Brother{i}" if i else "Sergeant", first.get("bro") if i else None)
            first.setdefault("bro", p) if i else None
            return p

        def make_g(i, M):
            p = hopper3d.build(M, i == 0, f"Grunt{i}" if i else "Alpha", first.get("gru") if i else None)
            first.setdefault("gru", p) if i else None
            return p
    cast = [("bro", i, make_b(i, MC)) for i in range(5)] + [("gru", i, make_g(i, MC)) for i in range(10)]
    if designs:
        for side, i, parts in cast:
            act(side, i, parts, motion, frames)
        import detail
        import dust
        detail.animate(cast, frames)
        for m in {*M.values(), *MC.values()}:
            if m.name not in ("sun", "beacon") and not m.name.startswith("title"):
                look.haze(m)
        dust.animate(cast)
        cast = []
    for side, i, parts in cast:
        st = [stage(side, i, f) for f in frames]
        root = parts["root"]
        if side != "bro":
            root.rotation_euler[2] = math.pi
        bake(root, "location", frames, [(x, y, z + a["z"]) for x, y, z, _, a in st])
        if any(p for _, _, _, p, _ in st):
            bake(root, "rotation_euler", frames, [(0, p, root.rotation_euler[2]) for _, _, _, p, _ in st])
        for key, ob in parts.items():
            if key == "root" or not any(key in a for *_, a in st):
                continue
            bake(ob, "rotation_euler", frames, [(0, a.get(key, 0), 0) for *_, a in st])
        if side == "bro":     # visors light one by one, the Sergeant last
            on = RANGES["02_brothers"][0] + [35, 9, 15, 21, 27][i]
            reveal(parts["visor"], lambda f: f >= on)
        else:                 # seams come up in shot 3, the Alpha's last
            on = RANGES["03_grunts"][0] + (17 if i == 0 else 1 + i)
            for g in ("seam", "spine", "eye"):
                reveal(parts[g], lambda f: f >= on)

    # title card
    a0 = RANGES["10_title"][0]
    M["black"] = material("title black", (.004, .008, .009), 1)
    M["white"] = material("title white", (.95, .98, .97), 1)
    M["teal"] = material("title teal", (.10, .62, .62), 1.3)
    M["orange"] = material("title orange", (1, .25, .07), 1.3)
    box("Title.back", (0, 0, 0), (60, .1, 40), M["black"], pivot=(0, TITLE_Y + 4, 0))
    font = bpy.data.fonts.load(os.path.join(HERE, "fonts", "BarlowCondensed-Bold.ttf"))
    holder = empty("Title")
    holder.location = (0, TITLE_Y, 0)
    for body, z, size, mat in (("SCIENCE", .95, .75, "teal"), ("BATTLE SIMULATOR", -.1, 1.2, "white")):
        c = bpy.data.curves.new(body, "FONT")
        c.body, c.font, c.size, c.align_x = body, font, size, "CENTER"
        c.materials.append(M[mat])
        o = bpy.data.objects.new("Title." + body, c)
        o.parent, o.location, o.rotation_euler = holder, (0, 0, z), (math.pi / 2, 0, 0)
        sc.collection.objects.link(o)
    reveal(holder, lambda f: 1 + .10 * math.exp(-max(0, f - a0) / 3))
    c = bpy.data.curves.new("Tag", "FONT")
    c.body, c.font, c.size, c.align_x = "160 PTS VS 160 PTS.  WHO WINS?", font, .42, "CENTER"
    c.materials.append(M["orange"])
    tag = bpy.data.objects.new("Title.tag", c)
    tag.location, tag.rotation_euler = (0, TITLE_Y, -1.15), (math.pi / 2, 0, 0)
    sc.collection.objects.link(tag)
    reveal(tag, lambda f: f >= a0 + 24)
    flash = box("Title.flash", (0, 0, 0), (30, .01, 20), M["white"], pivot=(0, TITLE_Y - 5, 0))
    reveal(flash, lambda f: f == a0)
    for k in range(70):
        sgn = -1 if k % 2 else 1
        d = random.uniform(.02, .055)
        o = box("Spark", (0, 0, 0), (d * 2.5, d, d), M["orange" if sgn > 0 else "teal"])
        z0, sp, x1 = random.choice((random.uniform(-2.3, -1.85), random.uniform(-.2, 2))), random.uniform(.5, 1.5), random.uniform(.3, 3.6)
        y0 = TITLE_Y + random.uniform(.5, 2.5)
        if z0 > -1:                         # beside or above SCIENCE, never touching a letter
            far = 1 + (y0 - TITLE_Y) / 10
            z0, x1 = (1.0 + .35 * (z0 + .2)) * far, (1.1 + .68 * x1) * far
        rows = []
        for f in frames:
            t = max(0, f - a0) / FPS
            rows.append((sgn * (x1 + 3.5 * math.exp(-sp * t * 1.6)), y0, z0 + (.12 if z0 > 0 else .05) * t * sp))
        bake(o, "location", frames, rows)

    # cameras and markers
    for name, (a, b) in RANGES.items():
        cam = bpy.data.objects.new("CAM_" + name, bpy.data.cameras.new(name))
        cam.data.clip_end = 1000
        sc.collection.objects.link(cam)
        fr, loc, rot = list(range(a, b + 1)), [], []
        t0 = RANGES["08a_visor"][0] if name.startswith("08") else a
        for f in fr:
            p, tgt, lens = camera(name, (f - t0) / FPS, (f - a) / (b - a))
            loc.append(p)
            rot.append(tuple((Vector(tgt) - Vector(p)).to_track_quat("-Z", "Y").to_euler()))
        cam.data.lens = lens
        bake(cam, "location", fr, loc)
        bake(cam, "rotation_euler", fr, rot)
        mk = sc.timeline_markers.new(name, frame=a)
        mk.camera = cam
        if a == 1:
            sc.camera = cam
    sc.render.resolution_x, sc.render.resolution_y = 1280, 720


if __name__ == "__main__":
    out = os.path.abspath(sys.argv[-1])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    build("--designs" in sys.argv)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=True)
    print("saved", out, LAST, "frames")
