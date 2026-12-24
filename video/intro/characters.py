"""Designed characters for the intro, drop-in for the grey-box ones.

build_brother(i, M) and build_grunt(i, M) return the same part names on the
same joints as build_greybox.py, so stage() animates them unchanged. Index 0
is the leader (Sergeant / Alpha). Original designs: nothing here is traced
from an official miniature.
"""
import math
import random

import bmesh
import bpy
from mathutils import Euler, Vector

Y = Vector((0, 1, 0))


# ---------------------------------------------------------------- materials
def materials():
    """name -> material, used by both builders."""
    def base(name, col, rough=.5, metal=0.0, wear=None, wear_amt=0.0, mottled=0.0, scale=6, bump=0.0, coat=0.0, cells=0, dirt=None):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        m.diffuse_color = (*col, 1)
        nt = m.node_tree
        N, L = nt.nodes, nt.links
        b = N["Principled BSDF"]
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = metal
        b.inputs["Coat Weight"].default_value = coat
        tex = N.new("ShaderNodeTexCoord")
        noise = N.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = 5
        L.new(tex.outputs["Object"], noise.inputs["Vector"])
        ramp = N.new("ShaderNodeMapRange")
        ramp.inputs["From Min"].default_value, ramp.inputs["From Max"].default_value = .35, .7
        L.new(noise.outputs[0], ramp.inputs[0])
        mix = N.new("ShaderNodeMixRGB")
        mix.inputs[1].default_value = (*col, 1)
        mix.inputs[2].default_value = (*[c * (1 - mottled) for c in col], 1)
        L.new(ramp.outputs[0], mix.inputs[0])
        out = mix
        if wear:    # rubbed edges: where a bevelled normal leaves the true one
            bev, geo = N.new("ShaderNodeBevel"), N.new("ShaderNodeNewGeometry")
            bev.samples = 4
            bev.inputs["Radius"].default_value = .012
            dot = N.new("ShaderNodeVectorMath")
            dot.operation = "DOT_PRODUCT"
            L.new(bev.outputs[0], dot.inputs[0])
            L.new(geo.outputs["Normal"], dot.inputs[1])
            edge = N.new("ShaderNodeMapRange")
            edge.inputs["From Min"].default_value, edge.inputs["From Max"].default_value = .985, .90
            L.new(dot.outputs["Value"], edge.inputs[0])
            n2 = N.new("ShaderNodeTexNoise")
            n2.inputs["Scale"].default_value = 14
            L.new(tex.outputs["Object"], n2.inputs["Vector"])
            br = N.new("ShaderNodeMapRange")
            br.inputs["From Min"].default_value, br.inputs["From Max"].default_value = .42, .6
            br.inputs["To Max"].default_value = wear_amt
            L.new(n2.outputs[0], br.inputs[0])
            mul = N.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            L.new(edge.outputs[0], mul.inputs[0])
            L.new(br.outputs[0], mul.inputs[1])
            out = N.new("ShaderNodeMixRGB")
            out.inputs[2].default_value = (*wear, 1)
            L.new(mul.outputs[0], out.inputs[0])
            L.new(mix.outputs[0], out.inputs[1])
        if dirt:    # settles where surfaces meet
            ao = N.new("ShaderNodeAmbientOcclusion")
            ao.samples = 4
            ao.inputs["Distance"].default_value = .07
            d = N.new("ShaderNodeMapRange")
            d.inputs["From Min"].default_value, d.inputs["From Max"].default_value = .75, .25
            d.inputs["To Max"].default_value = .85
            L.new(ao.outputs["AO"], d.inputs[0])
            dm = N.new("ShaderNodeMixRGB")
            dm.inputs[2].default_value = (*dirt, 1)
            L.new(d.outputs[0], dm.inputs[0])
            L.new(out.outputs[0], dm.inputs[1])
            out = dm
        L.new(out.outputs[0], b.inputs["Base Color"])
        if bump:
            bm = N.new("ShaderNodeBump")
            bm.inputs["Strength"].default_value = bump
            bm.inputs["Distance"].default_value = .02
            if cells:
                vo = N.new("ShaderNodeTexVoronoi")
                vo.inputs["Scale"].default_value = cells
                L.new(tex.outputs["Object"], vo.inputs["Vector"])
                L.new(vo.outputs["Distance"], bm.inputs["Height"])
            else:
                L.new(noise.outputs[0], bm.inputs["Height"])
            L.new(bm.outputs[0], b.inputs["Normal"])
        return m

    def glow(name, col, power):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        m.diffuse_color = (*col, 1)
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (*col, 1)
        b.inputs["Emission Color"].default_value = (*col, 1)
        b.inputs["Emission Strength"].default_value = power
        return m

    return {
        "paint": base("Brother paint", (.028, .165, .18), .58, .1, (.42, .48, .48), 1.0, .62, 7, .10, dirt=(.03, .026, .022)),
        "bone": base("Brother stripe", (.62, .60, .52), .5, 0, (.25, .25, .24), .7, .35, 8, dirt=(.07, .06, .05)),
        "suit": base("Brother undersuit", (.022, .028, .032), .75, 0, None, 0, .3, 20, .15),
        "metal": base("Bare metal", (.30, .31, .32), .33, .95, (.7, .7, .7), .8, .35, 9),
        "gun": base("Gunmetal", (.075, .082, .088), .4, .8, (.45, .45, .45), .7, .2, 9),
        "visor": glow("Visor glow", (.62, .93, 1), 5),
        "shell": base("Hive shell", (.030, .016, .020), .38, 0, (.26, .10, .045), .75, .5, 7, .35, .15, 34, (.008, .004, .004)),
        "hide": base("Hive hide", (.058, .025, .021), .58, 0, None, 0, .6, 9, .4, .05, 60, (.018, .007, .006)),
        "claw": base("Hive claw", (.46, .36, .25), .38, 0, (.8, .7, .55), .5, .6, 5, .25, .1, 0, (.07, .035, .02)),
        "glow": glow("Hive glow", (1, .13, .008), 2.4),
    }


# ---------------------------------------------------------------- geometry
def pw(c, e):
    return math.copysign(abs(c) ** (2 / e), c)


class Part:
    """Collects pieces into one mesh whose origin is the joint."""

    def __init__(self, M):
        self.M, self.bm, self.slots = M, bmesh.new(), []

    def slot(self, mat):
        if mat not in self.slots:
            self.slots.append(mat)
        return self.slots.index(mat)

    def take(self, bm, mat, bevel=0.0, solid=0.0, sub=0, mods=None):
        """Add a piece after running its modifiers."""
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        me = bpy.data.meshes.new("tmp")
        bm.to_mesh(me)
        bm.free()
        if not (bevel or solid or sub or mods):
            self._add(me, mat)
            return
        ob = bpy.data.objects.new("tmp", me)
        bpy.context.scene.collection.objects.link(ob)
        if solid:
            m = ob.modifiers.new("s", "SOLIDIFY")
            m.thickness, m.offset = solid, 0
        if sub:
            m = ob.modifiers.new("u", "SUBSURF")
            m.levels = m.render_levels = sub
        if bevel:
            m = ob.modifiers.new("b", "BEVEL")
            m.width, m.segments, m.limit_method, m.angle_limit = bevel, 1 if bevel < .008 or getattr(self, "chamfer", False) else 2, "ANGLE", .5
        if mods:
            mods(ob)
        dg = bpy.context.evaluated_depsgraph_get()
        done = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        self._add(done, mat)

    def _add(self, me, mat):
        n = len(self.bm.faces)
        self.bm.from_mesh(me)
        self.bm.faces.ensure_lookup_table()
        k = self.slot(mat)
        for f in self.bm.faces[n:]:
            f.material_index, f.smooth = k, True
        bpy.data.meshes.remove(me)

    # -- hard surface
    def hull(self, secs, mat, c=.3, axis=(0, 0, 1), bevel=.006):
        """Faceted armour: chamfered-box rings (x, y, z, half width in y, half depth)."""
        t = Vector(axis)
        side = Y if abs(t.y) < .5 else Vector((1, 0, 0))
        up = t.cross(side)
        bm = bmesh.new()
        rings = []
        for x, y, z, a, b in secs:
            k = min(a, b) * c
            pts = [(a, k - b), (a, b - k), (a - k, b), (k - a, b), (-a, b - k), (-a, k - b), (k - a, -b), (a - k, -b)]
            rings.append([bm.verts.new(Vector((x, y, z)) + side * u + up * v) for u, v in pts])
        for A, B in zip(rings, rings[1:]):
            for k in range(8):
                bm.faces.new((A[k], A[(k + 1) % 8], B[(k + 1) % 8], B[k]))
        bm.faces.new(rings[0])
        bm.faces.new(rings[-1])
        self.take(bm, mat, bevel)

    def bolt(self, c, d, r=.009, mat="metal"):
        c, d = Vector(c), Vector(d)
        ax = tuple(d)
        self.loft([(*(c - d * .01), r, r), (*(c + d * .006), r, r), (*(c + d * .009), r * .6, r * .6)], mat, 6, axis=ax) if abs(d.y) < .5 else \
            self.box(c, (r * 1.7, .018, r * 1.7), mat, .003)

    def panel(self, d, c, w, h, mat="paint", t=.02, bolts=True, back="gun", cut=.22, slope=.88):
        """Raised plate on a dark backing, facing unit direction d (+-X or +-Y)."""
        c, d = Vector(c), Vector(d)
        def sheet(gw, off, th, m, sl):
            p, q = c + d * (off - th), c + d * off
            self.hull([(*p, gw[0], gw[1]), (*q, gw[0] * sl, gw[1] * sl)], m, cut, tuple(d), .003)
        sheet((w / 2 + .008, h / 2 + .008), t * .45, .03, back, 1)
        sheet((w / 2, h / 2), t, .03, mat, slope)
        if bolts:
            o = Y if abs(d.y) < .5 else Vector((1, 0, 0))
            for a in (-1, 1):
                for b in (-1, 1):
                    self.bolt(c + d * t + o * a * (w * .5 * slope - .022) + Vector((0, 0, b * (h * .5 * slope - .022))), d, .007)

    def pipe(self, pts, r, mat="gun", n=10, ribs=0):
        P = [Vector(p) for p in pts]
        if ribs:       # corrugated hose: resample and pulse the radius
            out = []
            for k in range(ribs * 2 + 1):
                f = k / (ribs * 2) * (len(P) - 1)
                j = min(int(f), len(P) - 2)
                out.append((*P[j].lerp(P[j + 1], f - j), r * (1 if k % 2 else .78), r * (1 if k % 2 else .78)))
            self.loft(out, mat, n)
        else:
            self.loft([(*p, r, r) for p in P], mat, n)

    def piston(self, a, b, r=.018):
        a, b = Vector(a), Vector(b)
        self.pipe([a, a.lerp(b, .55)], r, "gun", 12)
        self.pipe([a.lerp(b, .5), b], r * .55, "metal", 10)

    # -- organic
    def flesh(self, tubes, mat, voxel=.011, smooth=4, wrinkle=.006, scale=.09):
        """Weld overlapping tubes into one muscled form and crease it."""
        bm = bmesh.new()
        for secs in tubes:
            P = [Vector(s[:3]) for s in secs]
            rings = []
            for i, s in enumerate(secs):
                t = (P[min(i + 1, len(P) - 1)] - P[max(i - 1, 0)]).normalized()
                ref = Y if abs(t.y) < .85 else Vector((0, 0, 1))
                side = (ref - t * ref.dot(t)).normalized()
                up = t.cross(side)
                rings.append([bm.verts.new(P[i] + side * s[3] * math.cos(a) + up * s[4] * math.sin(a))
                              for a in (math.tau * k / 14 for k in range(14))])
            fs = [bm.faces.new((A[k], A[(k + 1) % 14], B[(k + 1) % 14], B[k])) for A, B in zip(rings, rings[1:]) for k in range(14)]
            fs += [bm.faces.new(rings[0][::-1]), bm.faces.new(rings[-1])]
            bmesh.ops.recalc_face_normals(bm, faces=fs)

        def mods(ob):
            m = ob.modifiers.new("r", "REMESH")
            m.mode, m.voxel_size = "VOXEL", voxel
            m = ob.modifiers.new("s", "SMOOTH")
            m.factor, m.iterations = .5, smooth
            tx = bpy.data.textures.get("wrinkle") or bpy.data.textures.new("wrinkle", "MUSGRAVE")
            tx.noise_scale = scale
            m = ob.modifiers.new("d", "DISPLACE")
            m.texture, m.strength, m.mid_level = tx, wrinkle, .5
        self.take(bm, mat, mods=mods)

    def scute(self, x0, x1, r0, r1, a, c=(0, 0, 0), axis="x", mid=0, keel=.10, ridges=9, mat="shell", th=.012, jag=.18):
        """Ridged plate with a ragged trailing edge at x0; a = half angle, degrees."""
        nu, nv = 44, 9
        bm = bmesh.new()
        rows = []
        for j in range(nv + 1):
            q = j / nv
            flare = 1 + .10 * (1 - q) ** 2
            row = []
            for i in range(nu + 1):
                u = i / nu * 2 - 1
                rg = 1 + .022 * math.cos(u * math.pi * ridges) * (.35 + .65 * (1 - q)) + keel * math.exp(-(u * 7) ** 2)
                ang = math.radians(mid + a * u * (1 - .16 * (1 - q)))
                ra, rb = ((r0[z] * (1 - q) + r1[z] * q) * flare * rg for z in (0, 1))
                t = x0 + (x1 - x0) * q - (x1 - x0) * (1 - q) ** 3 * jag * (abs(math.sin(u * math.pi * ridges / 2)) - 1.6 * math.exp(-(u * 4) ** 2))
                v = (t, math.sin(ang) * ra, math.cos(ang) * rb) if axis == "x" else (math.cos(ang) * rb, math.sin(ang) * ra, t)
                row.append(bm.verts.new(Vector(v) + Vector(c)))
            rows.append(row)
        for A, B in zip(rows, rows[1:]):
            for i in range(nu):
                bm.faces.new((A[i], A[i + 1], B[i + 1], B[i]))
        self.take(bm, mat, .004, th)

    def horn(self, pts, r, mat="shell", rings=9, flat=1.0):
        """Ridged horn along a smooth path, thinning to a point."""
        P = [Vector(p) for p in pts]
        out, n = [], rings * 3
        for k in range(n + 1):
            f = k / n
            a = [p.copy() for p in P]
            while len(a) > 1:
                a = [u.lerp(v, f) for u, v in zip(a, a[1:])]
            w = r * (1 - f) ** .8 * (1 + (.13 if k % 3 == 1 else -.05)) + .0015
            out.append((*a[0], w * flat, w))
        self.loft(out, mat, 12)

    def box(self, c, s, mat, bevel=.015, taper=(1, 1), axis=0, rot=None, shear=0.0):
        """taper shrinks the two other axes at the + end of axis."""
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1)
        o = [k for k in range(3) if k != axis]
        for v in bm.verts:
            if v.co[axis] > 0:
                v.co[o[0]] *= taper[0]
                v.co[o[1]] *= taper[1]
                v.co[o[0]] += shear
            v.co = Vector(v.co[k] * s[k] for k in range(3))
            if rot:
                v.co.rotate(rot)
            v.co += Vector(c)
        self.take(bm, mat, bevel)

    def loft(self, secs, mat, n=20, e=2.0, bevel=0.0, axis=None, sub=0):
        """Tube through (x, y, z, half width in y, half depth). axis fixes ring facing."""
        bm = bmesh.new()
        P = [Vector(s[:3]) for s in secs]
        rings = []
        for i, s in enumerate(secs):
            t = Vector(axis) if axis else (P[min(i + 1, len(P) - 1)] - P[max(i - 1, 0)]).normalized()
            side = (Y - t * Y.dot(t)).normalized()
            up = t.cross(side)
            rings.append([bm.verts.new(P[i] + side * s[3] * pw(math.cos(a), e) + up * s[4] * pw(math.sin(a), e))
                          for a in (2 * math.pi * (k + .0) / n for k in range(n))])
        for A, B in zip(rings, rings[1:]):
            for k in range(n):
                bm.faces.new((A[k], A[(k + 1) % n], B[(k + 1) % n], B[k]))
        bm.faces.new(rings[0])
        bm.faces.new(rings[-1])
        self.take(bm, mat, bevel, 0, sub)

    def spike(self, a, b, r, mat, n=8, bend=(0, 0, 0)):
        a, b = Vector(a), Vector(b)
        mid = (a + b) / 2 + Vector(bend)
        self.loft([(*a, r, r), (*mid, r * .62, r * .62), (*b, .002, .002)], mat, n)

    def arc(self, axis, t0, t1, r0, r1, a0, a1, mat, c=(0, 0, 0), th=.03, e=2.0, bulge=0.0, bevel=.008, nu=14):
        """Curved plate round X (0 deg = up) or Z (0 deg = front). r = (y, other)."""
        bm = bmesh.new()
        rows = []
        for j in range(5):
            q = j / 4
            k = 1 + bulge * math.sin(math.pi * q)
            ra, rb = ((r0[z] + (r1[z] - r0[z]) * q) * k for z in (0, 1))
            row = []
            for i in range(nu + 1):
                a = math.radians(a0 + (a1 - a0) * i / nu)
                s, co, t = pw(math.sin(a), e) * ra, pw(math.cos(a), e) * rb, t0 + (t1 - t0) * q
                v = (t, s, co) if axis == "x" else (co, s, t)
                row.append(bm.verts.new(Vector(v) + Vector(c)))
            rows.append(row)
        for A, B in zip(rows, rows[1:]):
            for i in range(nu):
                bm.faces.new((A[i], A[i + 1], B[i + 1], B[i]))
        self.take(bm, mat, bevel, th)

    def slab(self, pts, y, th, mat, bevel=.01):
        """Flat plate cut to an outline in the XZ plane."""
        bm = bmesh.new()
        A = [bm.verts.new((x, y - th / 2, z)) for x, z in pts]
        B = [bm.verts.new((x, y + th / 2, z)) for x, z in pts]
        bm.faces.new(A)
        bm.faces.new(B)
        for k in range(len(pts)):
            q = (k + 1) % len(pts)
            bm.faces.new((A[k], A[q], B[q], B[k]))
        self.take(bm, mat, bevel)

    def finish(self, name, parent, pivot):
        me = bpy.data.meshes.new(name)
        self.bm.to_mesh(me)
        self.bm.free()
        for s in self.slots:
            me.materials.append(self.M[s])
        me.set_sharp_from_angle(angle=.7)
        ob = bpy.data.objects.new(name, me)
        ob.parent, ob.location = parent, pivot
        bpy.context.scene.collection.objects.link(ob)
        return ob


CACHE = {}       # figures of one kind share meshes


class Rig:
    def __init__(self, name, M, scale, share=None):
        self.share = share
        self.name, self.M = name, M
        r = bpy.data.objects.new(name, None)
        bpy.context.scene.collection.objects.link(r)
        r.scale = (scale,) * 3
        self.p = {"root": r}

    def part(self, key, parent, pivot, draw):
        if self.share:
            ck = (self.share, key)
            old = bpy.data.objects.get(CACHE.get(ck, ""))
            if old:
                ob = bpy.data.objects.new(f"{self.name}.{key}", old.data)
                ob.parent, ob.location = self.p[parent], pivot
                bpy.context.scene.collection.objects.link(ob)
                self.p[key] = ob
                return
            CACHE[ck] = f"{self.name}.{key}"
        q = Part(self.M)
        draw(q)
        self.p[key] = q.finish(f"{self.name}.{key}", self.p[parent], pivot)


# ---------------------------------------------------------------- Brothers
F, B = (1, 0, 0), (-1, 0, 0)


def build_brother(i, M):
    """Salvage-diver armour: flat faceted plates over a hosed undersuit."""
    lead = i == 0
    R = Rig("Sergeant" if lead else f"Brother{i}", M, 1.08 if lead else 1.0)
    trim = "bone" if lead else "metal"

    def hip(q):
        q.hull([(0, 0, -.10, .13, .12), (0, 0, .0, .235, .16), (0, 0, .11, .22, .16)], "suit")
        q.hull([(0, 0, .050, .268, .200), (0, 0, .120, .262, .195)], "gun", .35)
        q.panel(F, (.195, 0, .085), .12, .085, trim, .025)
        for y in (-.13, .13):
            q.hull([(.20, y, .055, .035, .02), (.205, y, .11, .035, .02)], "gun", .2, bevel=.003)
        q.hull([(.165, 0, -.17, .045, .02), (.195, 0, -.02, .085, .028), (.19, 0, .05, .08, .02)], "paint", .4)
        q.panel(F, (.205, 0, -.05), .07, .11, "paint", .018, False)
        for y in (-1, 1):      # two-piece tassets
            q.hull([(.03, y * .285, -.05, .022, .125), (0, y * .265, .07, .02, .12)], "paint", .5)
            q.hull([(.03, y * .30, -.17, .018, .095), (.03, y * .28, -.03, .018, .115)], "paint", .5)
            q.bolt((.09, y * .30, .02), (0, y, 0))
            q.bolt((-.05, y * .30, .02), (0, y, 0))
            q.box((.03, y * .318, -.14), (.13, .008, .018), "bone", .002)
            q.hull([(-.225, y * .13, -.03, .055, .045), (-.225, y * .13, .09, .055, .045)], "gun", .25)
            q.box((-.272, y * .13, .055), (.012, .115, .012), "metal", .003)
    R.part("hip", "root", (0, 0, 1.1), hip)

    def torso(q):
        q.hull([(0, 0, -.06, .215, .155), (0, 0, .20, .24, .17)], "suit")
        for k in range(4):     # overlapping belly lames
            z = -.035 + k * .058
            q.hull([(.012, 0, z, .232 + k * .011, .165 + k * .01), (.012, 0, z + .046, .246 + k * .011, .178 + k * .01)],
                   "gun" if k % 2 else "paint", .45, bevel=.004)
        for y in (-1, 1):
            q.piston((.11, y * .268, .0), (.14, y * .31, .24), .02)
            q.pipe([(-.05, y * .22, -.02), (-.06, y * .28, .10), (-.08, y * .30, .22)], .018, "suit", ribs=9)
        q.hull([(.0, 0, .17, .27, .18), (.02, 0, .26, .345, .235), (.03, 0, .46, .385, .265), (.0, 0, .60, .355, .235),
                (-.02, 0, .67, .26, .18)], "paint", .42, bevel=.01)
        for y in (-1, 1):
            q.panel(F, (.283, y * .165, .485), .25, .19, "paint", .035, cut=.35)
            q.panel(F, (.262, y * .15, .335), .19, .075, "paint", .022, False)
            q.box((.318, y * .165, .425), (.008, .15, .014), "bone", .002)
            for k in range(3):
                q.box((.291, y * .15 , .315 + k * .018), (.006, .12, .007), "gun", .001)
            q.panel((0, y, 0), (.05, y * .372, .38), .20, .12, "gun", .018)
            for k in range(4):
                q.box((-.01 + k * .038, y * .392, .38), (.014, .012, .085), "metal", .003)
            q.panel(F, (.222, y * .185, .245), .15, .06, "gun", .016, False)
            q.panel((0, y, 0), (.03, y * .345, .255), .22, .075, "paint", .016)
            q.panel(B, (-.20, y * .27, .42), .12, .28, "paint", .02)
            q.box((.10, y * .39, .52), (.14, .012, .05), "bone" if y > 0 else "gun", .003)
            q.pipe([(.20, y * .315, .30), (.17, y * .37, .40), (.12, y * .385, .47)], .010, "suit", ribs=9)
            q.panel(F, (.175, y * .24, .615), .12, .05, "gun", .02, False)
        q.hull([(.27, 0, .24, .028, .03), (.30, 0, .32, .034, .035), (.305, 0, .54, .03, .03), (.25, 0, .61, .025, .03)], "gun", .4)
        q.box((.342, 0, .47), (.012, .022, .07), "visor", .003)
        q.box((.340, 0, .36), (.014, .034, .034), "metal", .006)
        # collar: open-fronted segments round the helmet
        for a0, a1 in ((44, 100), (106, 177), (183, 254), (260, 316)):
            q.arc("z", .60, .765, (.255, .25), (.225, .225), a0, a1, "paint", c=(.02, 0, 0), th=.032, bevel=.007, nu=8)
        q.arc("z", .59, .665, (.25, .255), (.235, .245), -40, 40, "gun", c=(.02, 0, 0), th=.03, bevel=.006, nu=8)
        for a in (60, 85, 275, 300):
            t = math.radians(a)
            q.bolt((.02 + math.cos(t) * .258, math.sin(t) * .262, .64), (math.cos(t), 0, 0) if abs(math.cos(t)) > .5 else (0, math.copysign(1, math.sin(t)), 0))
        for z in (.62, .655, .69, .725):
            q.loft([(.03, 0, z, .135, .13), (.03, 0, z + .018, .145, .14), (.03, 0, z + .034, .135, .13)], "suit", 18, axis=(0, 0, 1))
        for y in (-1, 1):
            q.pipe([(.22, y * .27, .56), (.20, y * .31, .65), (.05, y * .31, .71), (-.12, y * .28, .70), (-.24, y * .22, .62)], .023, "suit", ribs=16)
            q.bolt((.235, y * .27, .56), F, .024, "metal")
    R.part("torso", "hip", (0, 0, .1), torso)

    def pack(q):
        q.hull([(-.31, 0, .12, .21, .06), (-.31, 0, .60, .24, .07)], "gun", .4)
        for y in (-1, 1):
            q.hull([(-.38, y * .125, .10, .05, .05), (-.38, y * .125, .14, .083, .083), (-.38, y * .125, .56, .083, .083),
                    (-.38, y * .125, .61, .045, .045)], "paint", .55)
            for z in (.17, .34, .50):
                q.hull([(-.38, y * .125, z, .09, .09), (-.38, y * .125, z + .025, .09, .09)], "metal", .55, bevel=.003)
            q.pipe([(-.38, y * .125, .60), (-.38, y * .125, .68), (-.33, y * .16, .715), (-.26, y * .18, .69)], .018, "metal")
            q.box((-.466, y * .125, .42), (.012, .05, .09), "bone", .003)
            q.pipe([(-.36, y * .05, .08), (-.33, y * .10, .01), (-.24, y * .13, .0)], .016, "suit", ribs=8)
        for k in range(7):     # radiator between the tanks
            q.box((-.40, 0, .16 + k * .05), (.09, .075, .018), "metal", .003)
        if lead or i == 3:
            q.hull([(-.30, .225, .52, .02, .025), (-.30, .225, .66, .016, .02)], "gun")
            q.pipe([(-.30, .225, .64), (-.32, .23, .92), (-.36, .235, 1.20)], .006, "metal", 6)
            q.pipe([(-.27, .235, .62), (-.27, .24, .86)], .005, "metal", 6)
    R.part("pack", "torso", (0, 0, 0), pack)

    def head(q):
        q.hull([(.0, 0, -.02, .105, .115), (.01, 0, .06, .132, .155), (.0, 0, .20, .140, .165), (-.01, 0, .285, .125, .145),
                (-.025, 0, .335, .075, .095)], "paint", .5, bevel=.007)
        q.hull([(.02, 0, .243, .152, .172), (.012, 0, .285, .137, .160)], "paint", .5, bevel=.005)     # brow
        q.hull([(.022, 0, .165, .146, .160), (.022, 0, .245, .146, .160)], "suit", .5, bevel=.002)     # visor recess
        q.hull([(.13, 0, .005, .05, .035), (.165, 0, .06, .062, .045), (.155, 0, .135, .045, .04)], "gun", .4)
        for k in range(4):
            q.box((.212 - abs(k - 1.5) * .006, 0, .035 + k * .024), (.012, .072, .010), "metal", .002)
        for y in (-1, 1):
            q.panel((0, y, 0), (.0, y * .137, .185), .10, .11, "gun", .022, False)
            q.bolt((.0, y * .162, .185), (0, y, 0), .024)
            q.hull([(.10, y * .118, .03, .014, .05), (.09, y * .134, .15, .014, .065)], "paint", .4, bevel=.004)     # cheek
            q.pipe([(.15, y * .06, .045), (.12, y * .125, .015), (.02, y * .135, .0), (-.07, y * .10, -.02)], .014, "suit", ribs=10)
            q.panel((0, y, 0), (-.085, y * .128, .10), .07, .07, "paint", .012, False)
        q.hull([(-.10, 0, .325, .018, .012), (.05, 0, .325, .018, .012)], "gun", axis=F)
        if lead:               # scar gouged through brow and cheek
            q.box((.187, -.062, .262), (.012, .012, .085), "metal", .002, rot=Euler((.4, 0, 0)))
            q.box((.157, -.108, .11), (.05, .014, .11), "metal", .002, rot=Euler((.4, 0, 0)))
        elif i % 2:
            q.box((.0, 0, .342), (.14, .022, .016), "bone", .003)
    R.part("head", "torso", (.05, 0, .72), head)
    R.part("visor", "head", (.17, 0, .2), lambda q: q.hull(
        [(-.140, 0, -.012, .1475, .1615), (-.140, 0, .018, .1475, .1615)], "visor", .5, bevel=0))
    if lead:
        R.part("crest", "head", (0, 0, .42), lambda q: (    # swept keel, notched from use
            q.hull([(-.17, 0, -.080, .026, .030), (.11, 0, -.082, .026, .024)], "gun", axis=F),
            q.slab([(.10, -.07), (.075, -.015), (.0, .025), (-.035, .012), (-.05, .038), (-.17, .070), (-.27, .072), (-.20, -.005), (-.165, -.07)], 0, .018, "bone", .004),
            q.slab([(.06, -.065), (.045, -.03), (-.02, -.005), (-.15, .03), (-.21, .038), (-.17, -.01), (-.15, -.065)], 0, .027, "gun", .003),
            [q.bolt((.03 - k * .05, t * .0135, -.045), (0, t, 0), .007) for k in range(4) for t in (-1, 1)]))

    for s, y in (("L", 1), ("R", -1)):
        big = y > 0
        O = (0, y, 0)

        def pad(q):
            o = y * .02
            w, h, d = (.128, .122, .195) if big else (.112, .110, .170)
            q.hull([(-d, o, -.03, w * .72, h * .72), (-d * .75, o, -.02, w, h), (d * .75, o, -.02, w, h), (d, o, -.03, w * .72, h * .72)],
                   "paint", .38, F, .008)
            for k in range(2):  # sliding lames under the cap
                g = 1 - k * .10
                q.hull([(-d * .8 * g, o + y * .008, -.128 - k * .050, w * .96 * g, .036), (d * .8 * g, o + y * .008, -.128 - k * .050, w * .96 * g, .036)],
                       "gun" if k == 0 else "paint", .4, F, .005)
            q.panel(O, (0, o + y * w, -.02), d * 1.25, h * 1.15, "paint", .03 if big else .02, cut=.3)
            n = (1 if lead else i) if big else 0
            for k in range(n):
                q.box(((k - (n - 1) / 2) * .05, o + y * (w + .031), -.02), (.026, .006, .10), "bone", .001)
            q.box((0, o, h - .02), (d * 1.1, .05, .014), "bone" if lead else "gun", .003)
            for x in (-1, 1):
                q.panel((x, 0, 0), (x * d * .985, o, -.03), w * 1.2, h * 1.1, "gun", .014, False)
                q.box((x * (d + .016), o, -.03), (.008, w * .7, .012), "metal", .002)
                q.bolt((x * d * .6, o + y * w * .72, h * .72), (0, 0, 1))
        R.part("pad" + s, "torso", (0, y * .55, .62), pad)

        def uarm(q):
            up = (0, 0, 1)
            q.loft([(0, 0, .08, .05, .05), (0, y * -.02, .03, .10, .10), (0, 0, -.06, .098, .10), (0, 0, -.13, .088, .092)], "suit", 18)
            q.loft([(0, 0, -.12 - k * .0145, .082 - (k % 2) * .010, .086 - (k % 2) * .010) for k in range(21)], "suit", 16, axis=up)
            q.panel(O, (0, y * .080, -.20), .12, .16, "paint", .024)
            q.panel(F, (.082, 0, -.22), .09, .12, "paint", .018, False)
            q.piston((-.095, 0, -.08), (-.085, 0, -.36), .016)
        R.part("uarm" + s, "torso", (0, y * .55, .55), uarm)

        def farm(q):
            up = (0, 0, 1)
            q.loft([(0, -.09, 0, .055, .055), (0, .09, 0, .055, .055)], "gun", 14, axis=(0, 1, 0))      # elbow drum
            q.bolt((0, y * .092, 0), O, .03)
            q.hull([(0, 0, -.045, .075, .085), (0, 0, -.10, .100, .112), (0, 0, -.21, .092, .100), (0, 0, -.275, .072, .080)], "paint", .5, bevel=.006)
            q.panel(O, (0, y * .096, -.16), .12, .13, "bone" if big and lead else "paint", .02)
            q.panel(F, (.105, 0, -.155), .09, .11, "gun", .014, False)
            q.pipe([(-.09, y * .04, -.04), (-.125, y * .04, -.14), (-.085, y * .035, -.27)], .014, "suit", ribs=10)
            q.loft([(0, 0, -.275 - k * .012, .062 - (k % 2) * .008, .066 - (k % 2) * .008) for k in range(6)], "suit", 14, axis=up)
            q.hull([(0, 0, -.345, .055, .060), (0, 0, -.44, .050, .050)], "gun", .4)
            for k in range(4):  # fingers wrap the grip
                z = -.372 - k * .026
                q.pipe([(.03, y * .045, z), (.062, y * .040, z), (.078, y * .0, z), (.062, -y * .040, z), (.02, -y * .048, z)], .0125, "suit", 8)
                q.box((.074, y * .02, z), (.018, .036, .021), "gun", .004)
        R.part("farm" + s, "uarm" + s, (0, 0, -.4), farm)

        def thigh(q):
            q.loft([(0, 0, .07, .085, .10), (0, 0, -.02, .115, .13), (0, 0, -.18, .112, .13), (0, 0, -.36, .092, .10), (0, 0, -.52, .072, .08)], "suit", 20)
            q.hull([(.02, y * .016, -.38, .100, .108), (.022, y * .024, -.22, .130, .138), (.015, y * .024, -.06, .128, .132)], "paint", .5, bevel=.007)
            q.panel(F, (.154, y * .020, -.21), .15, .22, "paint", .022)
            q.panel(O, (.02, y * .150, -.24), .14, .16, "gun", .018, False)
            q.box((.02, y * .172, -.24), (.09, .012, .012), "bone", .002)
            q.piston((-.115, 0, -.12), (-.085, 0, -.47), .02)
            for z in (-.40, -.425, -.45):
                q.loft([(0, 0, z, .092, .098), (0, 0, z - .012, .092, .098)], "gun", 16, axis=(0, 0, 1))
        R.part("thigh" + s, "hip", (0, y * .2, -.05), thigh)

        def shin(q):
            q.loft([(0, -.095, 0, .062, .062), (0, .095, 0, .062, .062)], "gun", 14, axis=(0, 1, 0))
            q.bolt((0, y * .097, 0), O, .034)
            q.hull([(.055, 0, -.10, .060, .040), (.085, 0, .0, .078, .042), (.055, 0, .085, .055, .035)], "paint", .5)   # knee
            q.bolt((.128, 0, .0), F, .016)
            q.hull([(0, 0, -.06, .088, .095), (-.005, 0, -.16, .118, .132), (-.003, 0, -.28, .108, .118), (0, 0, -.41, .080, .088)], "paint", .5, bevel=.007)
            q.panel(F, (.120, 0, -.215), .115, .19, "paint", .022)
            q.box((.146, 0, -.215), (.006, .028, .13), trim, .002)
            q.panel(O, (-.01, y * .113, -.22), .12, .13, "gun", .016, False)
            for k in range(4):
                q.box((-.01, y * .131, -.18 - k * .026), (.085, .010, .010), "metal", .002)
            for t in (-.045, .045):
                q.piston((-.128, t, -.13), (-.075, t, -.45), .015)
            q.loft([(0, 0, -.40 - k * .012, .078 - (k % 2) * .010, .085 - (k % 2) * .010) for k in range(7)], "suit", 16, axis=(0, 0, 1))
        R.part("shin" + s, "thigh" + s, (0, 0, -.52), shin)

        def foot(q):
            q.hull([(-.15, 0, -.035, .095, .025), (.24, 0, -.035, .108, .025)], "gun", .4, F)
            for k in range(6):
                q.box((-.12 + k * .065, 0, -.054), (.032, .20, .012), "suit", .003)
            q.hull([(-.155, 0, .0, .075, .035), (-.08, 0, .02, .092, .055), (.05, 0, .025, .092, .058)], "paint", .5, F)
            q.hull([(.055, 0, .012, .098, .046), (.14, 0, .0, .108, .036), (.235, 0, -.014, .080, .018)], "paint", .45, F)
            q.hull([(.03, 0, .035, .100, .045), (.07, 0, .03, .100, .042)], "gun", .5, F)
            for t in (-1, 1):
                q.bolt((-.04, t * .092, .01), (0, t, 0), .016)
                q.bolt((.13, t * .06, .034), (0, 0, 1), .008)
        R.part("foot" + s, "shin" + s, (0, 0, -.47), foot)

    def grip(q):
        q.pipe([(-.20, 0, 0), (.10, 0, 0)], .026, "suit", ribs=12)
        q.hull([(-.23, 0, 0, .032, .032), (-.19, 0, 0, .036, .036)], "metal", .4, F)

    def chainsword(q):
        q.slab([(.10, -.08), (.16, -.125), (.40, -.125), (.46, -.07), (.46, .085), (.38, .135), (.18, .135), (.10, .08)], 0, .10, "paint", .008)
        for t in (-1, 1):
            q.panel((0, t, 0), (.285, t * .05, .0), .20, .15, "gun", .02)
            for k in range(4):
                q.box((.235 + k * .033, t * .073, .0), (.012, .010, .085), "metal", .002)
            q.bolt((.425, t * .052, .045), (0, t, 0), .016)
            q.bolt((.425, t * .052, -.045), (0, t, 0), .016)
            q.box((.96, t * .026, 0), (.80, .010, .030), "bone", .003)
            for k in range(8):
                q.bolt((.60 + k * .10, t * .033, 0), (0, t, 0), .009)
        for z in (.0, .036, .072):
            q.pipe([(.19, .045, z + .055), (.13, .06, z + .085), (.03, .065, z + .098)], .013, "metal")
        q.pipe([(.40, -.055, .10), (.30, -.085, .14), (.14, -.07, .10), (.06, -.03, .02)], .011, "suit", ribs=14)
        q.slab([(.44, -.058), (1.47, -.044), (1.55, .0), (1.47, .044), (.44, .058)], 0, .038, "gun", .006)
        n = 24
        for k in range(n):     # chain: a link and a raked tooth, both edges
            x = .475 + k * .0415
            h = .058 - .014 * k / n
            for sg in (1, -1):
                q.box((x + .014, 0, sg * h), (.030, .046, .016), "metal", .003)
                q.slab([(x, sg * h), (x + .028, sg * h), (x + .046, sg * (h + .042)), (x + .026, sg * (h + .026))], .009 * (1 if k % 2 else -1), .014, "metal", .002)
        q.slab([(1.46, -.035), (1.55, -.018), (1.66, .0), (1.55, .018), (1.46, .035)], 0, .022, "metal", .006)
        q.slab([(.08, -.02), (.12, -.105), (-.12, -.125), (-.19, -.09), (-.19, -.07), (-.11, -.10), (.06, -.085)], 0, .024, "metal", .004)

    def blade(q):              # ship-breaker's cleaver with a cut-out spine
        q.hull([(.10, 0, 0, .04, .085), (.145, 0, 0, .034, .075)], "gun", .4, F)
        q.slab([(.14, -.048), (.74, -.066), (.90, -.03), (1.00, .035), (.80, .048), (.76, .032), (.70, .048), (.14, .045)], 0, .022, "metal", .007)
        for t in (-1, 1):
            q.slab([(.17, .0), (.66, -.004), (.70, .022), (.17, .028)], t * .010, .010, "gun", .002)
            for k in range(3):
                q.bolt((.22 + k * .18, t * .016, .013), (0, t, 0), .008)
        for k in range(5):     # nicks hammered into the edge
            q.box((.27 + k * .11, 0, -.053 - k * .0032), (.012, .026, .010), "gun", 0)
        grip(q)
    R.part("weapon", "farmR", (0, 0, -.42), chainsword if lead else blade)
    if lead:
        R.part("grip", "weapon", (0, 0, 0), grip)

    def pistol(q):
        q.hull([(.0, 0, .055, .032, .045), (.27, 0, .055, .034, .045), (.31, 0, .055, .026, .034)], "gun", .35, F)
        for t in (-1, 1):
            q.panel((0, t, 0), (.13, t * .032, .058), .15, .055, "paint", .012, False)
        for k in range(5):
            q.box((.06 + k * .045, 0, .102), (.026, .042, .012), "gun", .003)
        q.pipe([(.30, 0, .062), (.41, 0, .062)], .022, "metal", 14)
        q.hull([(.37, 0, .062, .028, .028), (.41, 0, .062, .028, .028)], "gun", .5, F, .003)
        q.hull([(.12, 0, -.07, .024, .034), (.12, 0, .02, .024, .034)], "gun", .3)
        q.hull([(-.01, 0, -.075, .024, .03), (.01, 0, .02, .024, .03)], "suit", .4)
    R.part("pistol", "farmL", (0, 0, -.42), pistol)
    return R.p


# ---------------------------------------------------------------- Grunts
# spine profile: x, z, half width, half height. Deep chest, tucked waist.
PROF = [(-.52, .03, .045, .05), (-.40, .035, .080, .085), (-.24, .045, .078, .082), (-.08, .040, .108, .128), (.10, .020, .138, .178),
        (.24, .030, .138, .172), (.36, .080, .105, .125), (.46, .125, .075, .088), (.56, .160, .062, .072)]


def spine_at(x):
    for a, b in zip(PROF, PROF[1:]):
        if x <= b[0]:
            k = (x - a[0]) / (b[0] - a[0])
            return [a[j] + (b[j] - a[j]) * k for j in range(1, 4)]
    return PROF[-1][1:]


def skin(x, deg, k=1.0):
    """Point on the trunk at angle deg from the top."""
    z, w, h = spine_at(x)
    a = math.radians(deg)
    return (x, math.sin(a) * w * k, z + math.cos(a) * h * k)


def build_grunt(i, M):
    """Lean pack hunter: ribbed flank, ridged scutes, reaping forelimbs."""
    lead = i == 0
    R = Rig("Alpha" if lead else f"Grunt{i}", M, 1.4 if lead else random.Random(i + 40).uniform(.93, 1.07),
            None if lead else "grunt")
    rnd = random.Random(5)

    def body(q):
        t = [[(x, 0, z, w, h) for x, z, w, h in PROF]]
        for y in (-1, 1):
            t += [[(.26, y * .07, .06, .07, .08), (.34, y * .17, .085, .062, .07), (.355, y * .245, .08, .05, .055)],     # reaping shoulder
                  [(.18, y * .08, -.02, .075, .10), (.27, y * .15, -.05, .068, .085), (.30, y * .215, -.085, .052, .06)],  # foreleg shoulder
                  [(-.18, y * .04, .05, .06, .06), (-.28, y * .13, .03, .082, .09), (-.32, y * .235, -.02, .065, .075)],    # haunch
                  [(.12, y * .05, -.14, .035, .03), (.30, y * .06, -.06, .04, .035), (.44, y * .035, .06, .028, .028), (.54, y * .02, .10, .02, .02)],  # throat
                  [(-.42, y * .05, .06, .03, .03), (-.10, y * .085, .10, .036, .03), (.20, y * .10, .15, .042, .035), (.42, y * .06, .17, .026, .024)]]  # back
            for k in range(7):  # ribs, sweeping back as they drop
                x = .215 - k * .062
                t.append([(*skin(x - .055 * f, 48 + 112 * f, 1.02), .0125, .0125) for f in (0, .25, .5, .75, 1)])
        q.flesh(t, "hide", .0095, 2, .007, .07)
        for k in range(10):    # scutes overlap like roof slates, tail to neck
            x0 = -.47 + k * .098
            (z0, w0, h0), (z1, w1, h1) = spine_at(x0), spine_at(x0 + .13)
            q.scute(x0, x0 + .135, (w0 * 1.10 + .012, h0 * 1.08 + .010), (w1 * 1.0 + .004, h1 * 1.0 + .004), 58 - k * 1.2,
                    (0, 0, (z0 + z1) / 2), keel=.16, ridges=7)
            if k < 9:
                L = (.05 + .05 * math.sin(k / 9 * math.pi)) * (1.6 if lead else 1)
                top = z0 + h0 * 1.2 + .012
                q.horn([(x0 + .05, 0, top - .02), (x0 - .0, 0, top + L * .6), (x0 - L * .9, 0, top + L * .8)], .017, rings=4, flat=.6)
            if lead and 1 < k < 8:
                for y in (-1, 1):
                    p = Vector(skin(x0 + .04, 50, 1.12))
                    q.horn([(p.x, y * p.y, p.z), (p.x - .03, y * (p.y + .03), p.z + .035), (p.x - .10, y * (p.y + .035), p.z + .04)], .014, rings=4)
    R.part("body", "root", (0, 0, .8), body)

    def seam(q):               # light leaking between the ribs
        for y in (-1, 1):
            for k in range(6):
                x = .184 - k * .062
                pts = [skin(x - .055 * f, 48 + 112 * f, 1.0) for f in (.12, .3, .5, .7, .86)]
                q.loft([(p[0], y * p[1], p[2], r, r) for p, r in zip(pts, (.002, .0085, .0105, .008, .002))], "glow", 8)
    R.part("seam", "body", (0, 0, 0), seam)

    def spine(q):              # gill cuts on the neck
        for y in (-1, 1):
            for k in range(3):
                x = .37 + k * .045
                pts = [skin(x - .02 * f, 62 + 62 * f, 1.03) for f in (0, .33, .66, 1)]
                q.loft([(p[0], y * p[1], p[2], r, r) for p, r in zip(pts, (.002, .009, .008, .002))], "glow", 8)
    R.part("spine", "body", (0, 0, 0), spine)

    def head(q):
        t = [[(-.10, 0, -.02, .058, .068), (.0, 0, .015, .072, .080), (.10, 0, .035, .070, .070), (.22, 0, .022, .050, .048),
              (.38, 0, -.004, .030, .032), (.50, 0, -.030, .018, .022), (.555, 0, -.075, .006, .008)],
             [(-.06, 0, .075, .012, .014), (.10, 0, .110, .013, .014), (.28, 0, .068, .011, .012), (.46, 0, .004, .008, .009)]]
        for y in (-1, 1):
            t += [[(-.04, y * .055, -.01, .022, .026), (.10, y * .078, .008, .020, .020), (.22, y * .058, -.004, .015, .015), (.40, y * .030, -.022, .010, .012)],
                  [(.0, y * .058, .070, .016, .016), (.13, y * .068, .072, .018, .014), (.24, y * .046, .050, .012, .010), (.32, y * .028, .034, .008, .008)]]
        q.flesh(t, "shell", .0065, 2, .004, .05)
        q.scute(-.10, .10, (.080, .090), (.066, .074), 70, (0, 0, .022), keel=.14, ridges=7, th=.010)
        for y in (-1, 1):
            for k, L in enumerate((.17, .13, .09)):     # swept cheek spines
                z = .035 - k * .035
                q.horn([(.0, y * .066, z), (-.05, y * (.12 - k * .01), z + .01), (-L - .02, y * (.125 - k * .012), z + .03 - k * .015)], .015 - k * .002, "claw", 5)
            for k in range(9):
                x = .17 + k * .038
                L = (.030, .046, .034, .040, .028, .050, .032, .038, .026)[k]
                w = .052 - (x - .17) * .108
                q.horn([(x, y * w, -.012 - k * .004), (x + .006, y * (w + .006), -.03 - k * .004), (x - .004, y * w, -.014 - k * .004 - L)], .0065, "claw", 2)
    R.part("head", "body", (.5, 0, .15), head)

    def eye(q):                # three slits tucked under the brow
        for y in (-1, 1):
            for k in range(3):
                x = .115 + k * .046
                w = .0745 - k * .0115
                q.loft([(x - .017, y * (w + .004), .044 - k * .006, .001, .001), (x, y * w, .046 - k * .006, .006, .0075), (x + .019, y * (w - .005), .040 - k * .006, .001, .001)], "glow", 8)
    R.part("eye", "head", (0, 0, 0), eye)

    def jaw(q):
        t = []
        for y in (-1, 1):      # mandibles split at the chin
            t.append([(-.06, y * .050, .02, .018, .032), (.06, y * .062, -.012, .017, .028), (.20, y * .050, -.030, .013, .018),
                      (.34, y * .034, -.030, .010, .013), (.43, y * .022, -.004, .003, .004)])
        q.flesh(t, "shell", .006, 2, .003, .05)
        q.flesh([[(-.06, 0, .0, .045, .012), (.10, 0, -.022, .048, .010), (.24, 0, -.034, .034, .007)]], "hide", .006, 2, .006, .03)
        for y in (-1, 1):
            for k in range(8):
                x = .10 + k * .040
                w = .060 - (x - .06) * .098
                L = (.026, .036, .028, .044, .026, .034, .028, .040)[k]
                q.horn([(x, y * w, -.016), (x + .008, y * (w + .005), .0), (x - .002, y * w, -.012 + L)], .006, "claw", 2)
            q.horn([(-.03, y * .058, -.01), (-.06, y * .085, -.03), (-.13, y * .085, -.035)], .013, "claw", 4)
    R.part("jaw", "head", (.05, 0, -.07), jaw)

    if lead:                   # one whole horn, one snapped off
        def stump(q):
            q.loft([(.02 - k * .012, -.02 + k * .001, -.055 + k * .0085, .030 - k * .0005 + (.003 if k % 3 == 1 else 0), .032 - k * .0005 + (.003 if k % 3 == 1 else 0))
                    for k in range(12)], "shell", 14)
            for dy, dz, L in ((-.016, .012, .06), (.010, .014, .035), (.012, -.012, .045), (-.008, -.014, .02)):
                q.spike((-.105, -.01 + dy, .035 + dz), (-.115 - L, -.01 + dy, .045 + dz + L * .5), .012, "claw", 5)
        R.part("crestL", "head", (0, .1, .12), stump)
        R.part("crestR", "head", (0, -.1, .12), lambda q: q.horn(
            [(.03, .03, -.06), (-.14, .0, .05), (-.34, -.05, .10), (-.52, -.04, .02), (-.70, .02, .10)], .036, rings=16))
    else:
        R.part("crest", "head", (0, 0, .12), lambda q: [q.horn(
            [(.0, y * .045, -.055), (-.12, y * .07, .02), (-.26, y * .085, .04), (-.40, y * .06, .0)], .022, rings=10) for y in (-1, 1)])

    k = 1.35 if lead else 1.0
    pts = [(-.05, 0, .0, .020, .026), (.06, 0, .055, .022, .036), (.18, 0, .108, .019, .044), (.32, 0, .128, .016, .044), (.46, 0, .108, .013, .038),
           (.58, 0, .05, .010, .029), (.68, 0, -.035, .007, .018), (.75, 0, -.14, .001, .002)]
    for s, y in (("L", 1), ("R", -1)):
        def uarm(q):
            q.flesh([[(.0, 0, -.06, .042, .05), (.02, 0, .04, .046, .055), (.012, 0, .16, .040, .046), (.0, 0, .30, .026, .028), (0, 0, .43, .027, .032)],
                     [(-.02, 0, -.02, .034, .038), (-.045, 0, .09, .034, .036), (-.035, 0, .22, .022, .022), (-.012, 0, .38, .016, .016)],
                     [(.02, y * .02, .0, .022, .022), (.045, y * .022, .12, .022, .022), (.02, y * .015, .28, .012, .012)]], "hide", .0075, 2, .006, .05)
            for j in range(3):
                z = .30 - j * .115
                q.scute(z + .06, z - .075, (.048 + j * .007, .050 + j * .008), (.044 + j * .006, .046 + j * .007), 80, (-.012, 0, 0), "z", 180, .22, 5, th=.009)
            q.horn([(-.02, 0, .40), (-.09, 0, .45), (-.17, 0, .43)], .018, "claw", 5)
        R.part("uarm" + s, "body", (.35, y * .26, .08), uarm)

        def claw(q):
            q.loft([(p[0] * k, 0, p[2] * k, p[3] * k, p[4] * k) for p in pts], "claw", 6)
            # raised rib along the flat and a ridged sleeve at the root
            q.loft([(p[0] * k, 0, (p[2] + p[4] * .35) * k, p[3] * k * 1.25, p[4] * k * .22) for p in pts[1:7]], "shell", 8)
            q.flesh([[(-.05 * k, 0, -.015, .030 * k, .036 * k), (.03 * k, 0, .035 * k, .032 * k, .042 * k), (.11 * k, 0, .08 * k, .022 * k, .036 * k)]], "hide", .0065, 2, .008, .04)
            q.horn([(.02 * k, 0, .06 * k), (.10 * k, 0, .135 * k), (.24 * k, 0, .185 * k)], .020 * k, rings=6, flat=.7)
            for j in range(11):  # irregular serrations on the inner edge
                x = .15 + j * .048
                u, v = next((m, n) for m, n in zip(pts, pts[1:]) if x <= n[0])
                f = (x - u[0]) / (v[0] - u[0])
                z = u[2] - u[4] + f * (v[2] - v[4] - u[2] + u[4])
                L = (.018, .028, .014, .024, .032, .018, .026, .014, .022, .016, .012)[j] * (1.35 if lead else 1)
                q.spike((x * k, 0, (z + .010) * k), ((x - .022) * k, 0, (z - L) * k), .009 * k, "claw", 4)
        R.part("claw" + s, "uarm" + s, (0, 0, .42), claw)

        def toes(q, z, L):
            for a in (-.6, 0, .6):
                e = (L * math.cos(a) * .7, L * math.sin(a) * .8, z + .008)
                q.flesh([[(-.01, 0, z + .035, .016, .016), (e[0] * .55, e[1] * .6, z + .032, .012, .014), (*e, .009, .010)]], "hide", .005, 1, .003, .03)
                q.horn([(e[0] - .01, e[1], z + .014), (e[0] + .035, e[1] * 1.15, z + .022), (e[0] + .06, e[1] * 1.25, z - .008)], .011, "claw", 3)
            q.horn([(-.01, 0, z + .05), (-.05, 0, z + .05), (-.075, 0, z + .005)], .011, "claw", 3)

        def thigh(q):
            q.flesh([[(.02, 0, .06, .055, .075), (.03, y * .01, -.06, .066, .080), (.03, 0, -.20, .050, .056), (.012, 0, -.33, .030, .032), (0, 0, -.42, .028, .034)],
                     [(-.03, 0, .04, .045, .060), (-.055, y * .005, -.08, .052, .055), (-.045, 0, -.22, .034, .036), (-.022, 0, -.36, .016, .018)],
                     [(.04, y * .03, .0, .030, .034), (.055, y * .036, -.12, .028, .030), (.03, y * .018, -.27, .014, .016)]], "hide", .008, 2, .007, .06)
            for j in range(3):
                z = -.17 + j * .085
                q.scute(z - .045, z + .085, (.068 + j * .006, .074 + j * .012), (.064 + j * .006, .076 + j * .010), 58, (0, y * .012, 0), "z", y * 90, .10, 6, th=.009)
        R.part("thigh" + s, "body", (-.32, y * .25, -.02), thigh)

        def shin(q):
            q.flesh([[(.0, 0, .04, .028, .034), (-.012, 0, -.05, .032, .040), (-.012, 0, -.16, .022, .026), (-.004, 0, -.27, .015, .018), (0, 0, -.355, .018, .022)],
                     [(-.03, 0, .0, .018, .020), (-.045, 0, -.08, .018, .020), (-.028, 0, -.24, .007, .008), (-.014, 0, -.34, .008, .009)]], "hide", .0065, 2, .005, .05)
            q.scute(-.20, -.02, (.030, .034), (.040, .048), 70, (-.008, 0, 0), "z", 0, .25, 5, th=.008)
            q.scute(-.07, .055, (.042, .050), (.034, .042), 75, (-.004, 0, 0), "z", 0, .28, 5, th=.008)
            q.horn([(-.03, 0, .01), (-.08, 0, .03), (-.12, 0, .09)], .013, "claw", 4)
            toes(q, -.385, .13)
        R.part("shin" + s, "thigh" + s, (0, 0, -.4), shin)

        def fleg(q):
            q.flesh([[(0, 0, .05, .042, .050), (.008, 0, -.05, .044, .052), (.006, 0, -.17, .032, .036), (0, 0, -.29, .022, .024), (0, 0, -.365, .024, .028)],
                     [(-.02, 0, .02, .030, .032), (-.038, 0, -.08, .028, .030), (-.02, 0, -.22, .013, .014)]], "hide", .007, 2, .006, .05)
            for j in range(2):
                z = -.13 + j * .09
                q.scute(z - .05, z + .085, (.044 + j * .006, .050 + j * .008), (.044 + j * .006, .052 + j * .006), 60, (0, y * .008, 0), "z", y * 90, .12, 5, th=.008)
        R.part("fleg" + s, "body", (.3, y * .22, -.08), fleg)

        def fshin(q):
            q.flesh([[(0, 0, .03, .023, .027), (-.006, 0, -.05, .025, .030), (-.004, 0, -.16, .016, .018), (0, 0, -.32, .016, .019)]], "hide", .006, 2, .005, .05)
            q.scute(-.18, .035, (.024, .027), (.032, .038), 72, (-.002, 0, 0), "z", 0, .28, 5, th=.008)
            q.horn([(-.02, 0, .0), (-.06, 0, .02), (-.085, 0, .07)], .011, "claw", 4)
            toes(q, -.35, .11)
        R.part("fshin" + s, "fleg" + s, (0, 0, -.35), fshin)

    def tail(q):
        q.flesh([[(.08, 0, -.01, .050, .055), (-.10, 0, .0, .040, .044), (-.35, 0, .02, .026, .028), (-.60, 0, .045, .015, .016), (-.80, 0, .055, .008, .009)]], "hide", .007, 2, .005, .05)
        for j in range(13):
            x, w = .01 - j * .058, .050 * (1 - j * .060)
            z = .002 + j * .0045
            q.scute(x - .062, x + .012, (w * 1.10, w * 1.15), (w, w * 1.02), 95, (0, 0, z), keel=.30, ridges=5, th=.006, jag=.25)
            if j % 2 == 0:
                q.horn([(x - .02, 0, z + w * 1.1), (x - .04, 0, z + w * 1.1 + .025), (x - .075, 0, z + w + .035)], .009, "claw", 3)
        q.loft([(-.76, 0, .054, .010, .012), (-.82, 0, .060, .012, .034), (-.90, 0, .064, .008, .024), (-1.0, 0, .05, .001, .002)], "claw", 6)
        for a in (-1, 1):
            q.horn([(-.79, 0, .058), (-.83, a * .03, .06), (-.90, a * .05, .065)], .010, "claw", 4)
    R.part("tail", "body", (-.48, 0, .05), tail)
    return R.p
