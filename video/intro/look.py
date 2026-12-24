"""Dusk on the salt flat: sky, haze, ground, wrecks, beacon and light."""
import math
import random

import bpy
from mathutils import Vector, noise

SUN_AT = Vector((6, 280, 17))                 # the disc, as framed in the grey-box
SUN = SUN_AT.normalized()
HAZE = 170.0                                  # metres for the air to swallow two thirds


class Nodes:
    """Terse shader building: n.math("ADD", a, b) takes sockets or numbers."""

    def __init__(self, tree):
        self.t = tree

    def new(self, kind, **k):
        n = self.t.nodes.new("ShaderNode" + kind)
        for a, v in k.items():
            setattr(n, a, v)
        return n

    def put(self, sock, v):
        if hasattr(v, "node"):
            self.t.links.new(v, sock)
        else:
            sock.default_value = (*v, 1) if sock.type == "RGBA" and len(v) == 3 else v

    def math(self, op, a, b=0.0, clamp=False):
        n = self.new("Math", operation=op, use_clamp=clamp)
        self.put(n.inputs[0], a)
        self.put(n.inputs[1], b)
        return n.outputs[0]

    def dot(self, a, b):
        n = self.new("VectorMath", operation="DOT_PRODUCT")
        self.put(n.inputs[0], a)
        self.put(n.inputs[1], b)
        return n.outputs["Value"]

    def vec(self, op, a, b):
        n = self.new("VectorMath", operation=op)
        self.put(n.inputs[0], a)
        self.put(n.inputs[3] if op == "SCALE" else n.inputs[1], b)
        return n.outputs[0]

    def ramp(self, v, lo, hi, a=0.0, b=1.0):
        n = self.new("MapRange", interpolation_type="SMOOTHSTEP")
        for s, q in zip(n.inputs, (v, lo, hi, a, b)):
            self.put(s, q)
        return n.outputs[0]

    def mix(self, k, a, b, op="MIX"):
        n = self.new("MixRGB", blend_type=op)
        for s, q in zip(n.inputs, (k, a, b)):
            self.put(s, q)
        return n.outputs[0]

    def noise(self, vec, scale, detail=4.0, rough=.55):
        n = self.new("TexNoise")
        self.put(n.inputs["Vector"], vec)
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value, n.inputs["Roughness"].default_value = scale, detail, rough
        return n.outputs[0]


def horizon(n, ray):
    """Colour of the lowest air along a view ray: orange round the sun, mauve away from it."""
    s = n.math("MAXIMUM", n.dot(ray, tuple(SUN)), 0)
    c = n.mix(n.ramp(n.dot(ray, (0, 1, 0)), -1, 1), (.235, .200, .265), (.60, .315, .215))
    c = n.mix(n.math("POWER", s, 9), c, (1.0, .40, .15))
    return n.mix(n.math("MULTIPLY", n.math("POWER", s, 160), .8), c, (1.45, .66, .24))


def sky(sc):
    w = bpy.data.worlds.new("Dusk")
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    n = Nodes(nt)
    ray = n.new("TexCoord").outputs["Generated"]
    sep = n.new("SeparateXYZ")
    n.put(sep.inputs[0], ray)
    up = sep.outputs[2]
    c = n.mix(n.ramp(up, .015, .30), horizon(n, ray), (.155, .165, .245))
    c = n.mix(n.ramp(up, .25, .9), c, (.040, .062, .130))
    # long thin cloud bars, lit from below near the sun
    flat = n.vec("MULTIPLY", ray, (1.6, 1.6, 17))
    bars = n.ramp(n.noise(flat, 2.3, 6, .58), .50, .70)
    band = n.math("MULTIPLY", n.ramp(up, .03, .10), n.ramp(up, .42, .16))
    lit = n.mix(n.math("POWER", n.math("MAXIMUM", n.dot(ray, tuple(SUN)), 0), 5), (.215, .165, .215), (1.15, .46, .20))
    c = n.mix(n.math("MULTIPLY", n.math("MULTIPLY", bars, band), .75), c, lit)
    # the light it gives is stronger than it looks, most of all from behind the camera
    path = n.new("LightPath")
    fill = n.ramp(n.dot(ray, (0, -1, .25)), -.4, .8, 1.0, 5.0)
    k = n.math("ADD", n.math("MULTIPLY", path.outputs["Is Camera Ray"], n.math("SUBTRACT", 1.0, fill)), fill)
    grey = n.mix(.62, c, (.215, .185, .180))         # and less blue than it looks, or black shells turn navy
    c = n.mix(path.outputs["Is Camera Ray"], grey, c)
    bg, out = n.new("Background"), n.new("OutputWorld")
    n.put(bg.inputs[0], c)
    n.put(bg.inputs[1], k)
    nt.links.new(bg.outputs[0], out.inputs[0])
    sc.world = w


def haze(m):
    """Fade a material into the air with distance, for the camera only."""
    n = Nodes(m.node_tree)
    out = next(q for q in m.node_tree.nodes if q.type == "OUTPUT_MATERIAL" and q.inputs[0].is_linked)
    src = out.inputs[0].links[0].from_socket
    ray = n.vec("SCALE", n.new("NewGeometry").outputs["Incoming"], -1.0)
    d = n.new("CameraData").outputs["View Distance"]
    k = n.math("SUBTRACT", 1, n.math("EXPONENT", n.math("DIVIDE", d, -HAZE)))
    k = n.math("MULTIPLY", k, n.new("LightPath").outputs["Is Camera Ray"])
    e, x = n.new("Emission"), n.new("MixShader")
    n.put(e.inputs[0], horizon(n, ray))
    n.put(x.inputs[0], k)
    m.node_tree.links.new(src, x.inputs[1])
    m.node_tree.links.new(e.outputs[0], x.inputs[2])
    m.node_tree.links.new(x.outputs[0], out.inputs[0])


def surface(name, col, rough=.7, metal=0.0):
    """Principled material; returns it with its Nodes, so col and bump can be wired."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n = Nodes(m.node_tree)
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value, b.inputs["Metallic"].default_value = rough, metal
    b.inputs["Base Color"].default_value = (*col, 1)
    return m, n, b


def salt():
    """Cracked plates of salt with raised white rims, damp brown patches between."""
    m, n, b = surface("salt flat", (.5, .47, .44), .62)
    pos = n.new("NewGeometry").outputs["Position"]
    wob = n.new("TexNoise")
    n.put(wob.inputs["Vector"], pos)
    wob.inputs["Scale"].default_value, wob.inputs["Detail"].default_value = 1.1, 3
    p = n.vec("ADD", pos, n.vec("SCALE", wob.outputs["Color"], .55))

    def edge(scale):
        v = n.new("TexVoronoi", feature="DISTANCE_TO_EDGE")
        n.put(v.inputs["Vector"], p)
        v.inputs["Scale"].default_value = scale
        return v.outputs[0]
    big, small = edge(.55), edge(1.9)
    rim = n.ramp(big, .10, .015)
    crack = n.ramp(small, .035, .0)
    damp = n.ramp(n.noise(pos, .16, 5, .6), .44, .66)
    grain = n.noise(pos, 26, 5, .7)
    c = n.mix(damp, (.50, .455, .42), (.285, .225, .19))
    c = n.mix(n.math("MULTIPLY", crack, .55), c, (.17, .135, .115))
    c = n.mix(n.math("MULTIPLY", rim, .65), c, (.74, .69, .65))
    c = n.mix(.35, c, n.mix(grain, (.35, .35, .35), (.75, .75, .75)), "OVERLAY")
    n.put(b.inputs["Base Color"], c)
    h = n.math("ADD", n.math("MULTIPLY", rim, .055), n.math("MULTIPLY", crack, -.03))
    h = n.math("ADD", h, n.math("MULTIPLY", grain, .022))
    h = n.math("ADD", h, n.math("MULTIPLY", n.noise(pos, 2.2, 4), .05))
    bump = n.new("Bump")
    n.put(bump.inputs["Height"], h)
    bump.inputs["Distance"].default_value, bump.inputs["Strength"].default_value = 1, .75
    n.put(b.inputs["Normal"], bump.outputs[0])
    return m


def metal():
    m, n, b = surface("wreck", (.05, .045, .042), .8, .2)
    pos = n.new("NewGeometry").outputs["Position"]
    k = n.ramp(n.noise(pos, .55, 7, .65), .42, .62)
    n.put(b.inputs["Base Color"], n.mix(k, (.045, .046, .050), (.150, .070, .040)))
    return m


def mesh(name, v, f, mat, at=(0, 0, 0), rot=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(q) for q in v], [], f)
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    ob.location, ob.rotation_euler = at, rot
    bpy.context.scene.collection.objects.link(ob)
    return ob


def block(v, f, a, b, c=None):
    """Append a box between corners a and b; c scales its top."""
    k, c = len(v), c or 1
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    for z, s in ((a[2], 1), (b[2], c)):
        v += [(mx + (x - mx) * s, my + (y - my) * s, z) for x, y in ((a[0], a[1]), (b[0], a[1]), (b[0], b[1]), (a[0], b[1]))]
    f += [tuple(k + q for q in s) for s in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))]


def bar(v, f, a, b, r):
    a, b = Vector(a), Vector(b)
    d = (b - a).normalized()
    s = d.cross(Vector((0, .3, 1))).normalized() * r
    u = d.cross(s).normalized() * r
    k = len(v)
    v += [p + q for p in (a, b) for q in (s + u, s - u, -s - u, -s + u)]
    f += [tuple(k + q for q in t) for t in ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))]


def hulk(seed, L, H, mat, at, rot):
    """A crashed lander: plated hull, torn open to its ribs at one end, bridge and masts on top."""
    R = random.Random(seed)
    v, f = [], []
    n, torn = 15, R.uniform(.50, .64)
    ring = [(-.50, .10), (-.56, .45), (-.38, .82), (-.10, 1.0), (.22, .96), (.48, .70), (.55, .30), (.45, -.05)]
    grid = []
    for i in range(n + 1):
        u = i / n
        k = .42 + .58 * min(1, u * 3.2) ** .6 if u < .32 else 1 - .22 * max(0, u - .7) / .3
        grid.append([Vector(((u - .5) * L, y * H * 1.2 * k, z * H * (k if z > .2 else 1) + R.uniform(-.02, .02) * H)) for y, z in ring])
    for i in range(n):
        for j in range(len(ring) - 1):
            open_ = i / n > torn and R.random() < (i / n - torn) * 3.1 + .12
            if open_:
                continue
            g = R.uniform(.0, .025) * H
            k = len(v)
            q = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]
            c = sum(q, Vector()) / 4
            v += [c + (p - c) * .97 + (c - Vector((c.x, 0, H * .4))).normalized() * g for p in q]
            f.append((k, k + 1, k + 2, k + 3))
        if i / n > torn - .1:
            for a, b in zip(grid[i], grid[i][1:]):
                bar(v, f, a, b, H * .016)
    for j in (2, 4, 5):                       # stringers left sticking out past the break
        bar(v, f, grid[int(n * torn)][j], grid[n][j] + Vector((L * R.uniform(.02, .09), 0, -H * R.uniform(0, .15))), H * .013)
    x = -L * .17
    block(v, f, (x - L * .10, -H * .32, H * .9), (x + L * .08, H * .3, H * 1.24), .82)
    block(v, f, (x - L * .055, -H * .20, H * 1.2), (x + L * .03, H * .2, H * 1.46), .7)
    bar(v, f, (x, 0, H * 1.4), (x - L * .03, 0, H * 2.05), H * .014)
    bar(v, f, (x - L * .025, 0, H * 1.8), (x + L * .035, 0, H * 1.87), H * .009)
    bar(v, f, (x + L * .05, -H * .1, H * 1.2), (x + L * .12, -H * .1, H * 1.62), H * .010)
    for k in range(3):                        # guns and vents along the back
        x = L * (.02 + .10 * k)
        block(v, f, (x - .02 * L, -H * .3, H * .93), (x + .02 * L, -H * .06, H * R.uniform(1.02, 1.12)), .8)
    bar(v, f, (L * .02, -H * .2, H * 1.04), (L * .20, -H * .45, H * 1.20), H * .022)
    for _ in range(9):                        # plates thrown clear
        p = Vector((R.uniform(-.7, .8) * L, R.uniform(-1.9, -.7) * H, 0))
        s = R.uniform(.05, .16) * H
        block(v, f, p - Vector((s * 1.6, s, s)), p + Vector((s * 1.6, s * .7, s * R.uniform(.3, 1.3))), .6)
    return mesh("Wreck", v, f, mat, at, rot)


def beacon(mats, box):
    """Survey beacon: tripod, mast, caged lamp. The blinking lamp itself stays where it was."""
    v, f = [], []
    block(v, f, (-.16, -.16, 0), (.16, .16, .32), .8)
    block(v, f, (-.055, -.055, .3), (.055, .055, 1.02))
    block(v, f, (-.15, -.15, 1.0), (.15, .15, 1.07), .9)
    block(v, f, (-.14, -.14, 1.42), (.14, .14, 1.48), .6)
    for k in range(3):
        a = k * math.tau / 3 + .5
        d = Vector((math.cos(a), math.sin(a), 0))
        bar(v, f, d * .05 + Vector((0, 0, .72)), d * .62 + Vector((0, 0, .03)), .022)
        block(v, f, d * .62 - Vector((.08, .08, 0)), d * .62 + Vector((.08, .08, .05)), .7)
    for a in range(4):
        d = Vector((math.cos(a * math.pi / 2 + .785), math.sin(a * math.pi / 2 + .785), 0)) * .17
        bar(v, f, d + Vector((0, 0, 1.05)), d + Vector((0, 0, 1.44)), .010)
    block(v, f, (.06, -.13, .55), (.10, .13, .85))
    mesh("Beacon", v, f, mats["wreck"])


def clods(mat):
    """Lumps of salt crust, a few shapes shared by many."""
    R = random.Random(3)
    shapes = []
    for s in range(5):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=1)
        o = bpy.context.object
        for p in o.data.vertices:
            k = 1 + .55 * noise.noise(p.co * 1.3 + Vector((s * 7, 0, 0))) + .22 * noise.noise(p.co * 3.7 + Vector((0, s * 5, 0)))
            p.co = Vector((p.co.x * 1.3, p.co.y, max(-.2, round(p.co.z * k * 3.2) / 3.2 * .55 + p.co.z * .12))) * k
        o.data.materials.append(mat)
        shapes.append(o.data)
        bpy.data.objects.remove(o)
    for _ in range(420):
        y = R.choice((R.uniform(4.6, 45), R.uniform(4.6, 18), R.uniform(-4.9, -3.7)))
        r = R.uniform(.04, .22) * (.55 if y < 0 else 1) * (1.6 if R.random() < .08 else 1)
        ob = bpy.data.objects.new("Rock", R.choice(shapes))
        ob.location, ob.scale = (R.uniform(-48, 48), y, 0), (r * R.uniform(.8, 1.5), r, r * R.uniform(.6, 1.1))
        ob.rotation_euler = (0, 0, R.uniform(0, 6.3))
        bpy.context.scene.collection.objects.link(ob)


def dress(sc, M, box):
    """Everything that is not a figure. M gets the ground and wreck materials."""
    M["ground"], M["wreck"] = salt(), metal()
    M["rock"], n, b = surface("salt clod", (.46, .42, .39), .8)
    box("Ground", (0, 0, -.5), (6000, 6000, 1), M["ground"])
    beacon(M, box)
    clods(M["rock"])
    for s, x, y, L, H, tilt, yaw in ((4, -46, 78, 30, 7.5, .10, .22), (11, 38, 98, 38, 10, -.13, -.18), (23, 84, 88, 18, 6, .22, .5), (31, -108, 118, 40, 13, -.07, .1)):
        hulk(s, L, H, M["wreck"], (x, y, -H * .10), (0, tilt, yaw))
    bpy.ops.mesh.primitive_circle_add(vertices=96, radius=13.5, fill_type="NGON", location=SUN_AT, rotation=(math.pi / 2, 0, 0))
    disc = bpy.context.object
    disc.name = "Sun disc"
    for q in M["sun"].node_tree.nodes:
        if q.type == "EMISSION":
            q.inputs[0].default_value, q.inputs[1].default_value = (1, .80, .50, 1), 5
    disc.data.materials.append(M["sun"])
    for k in ("visible_diffuse", "visible_glossy", "visible_shadow", "visible_transmission"):
        setattr(disc, k, False)
    li = bpy.data.lights.new("Sun", "SUN")
    li.energy, li.color, li.angle = 9, (1, .50, .24), .035
    s = bpy.data.objects.new("Sun", li)
    s.rotation_euler = Vector((-.40, -1, -.235)).to_track_quat("-Z", "Y").to_euler()
    sc.collection.objects.link(s)
    sky(sc)
    sc.view_settings.view_transform, sc.view_settings.look = "Khronos PBR Neutral", "None"
