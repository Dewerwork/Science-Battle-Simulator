"""Do feet sink or skate? python check_feet.py scene.blend

For every character in the running shots: deepest point under the ground, and
how far a planted foot drifts per frame.
"""
import os
import sys

import bpy
import numpy as np

from build_greybox import RANGES

bpy.ops.wm.open_mainfile(filepath=os.path.abspath(sys.argv[1]))
sc = bpy.context.scene
who = {}
for o in bpy.data.objects:
    if o.type == "MESH" and o.name.split(".")[-1] in ("footL", "footR", "fshinL", "fshinR", "weapon", "clawL", "clawR"):
        v = np.array([p.co for p in o.data.vertices])
        lo = v[np.argsort(v[:, 2])[:60]] if "foot" in o.name or "fshin" in o.name else v[::9]
        who[o.name] = (o, np.c_[lo, np.ones(len(lo))])
sink, slip, down = {}, {}, {}
for shot in ("01_wide", "05_track", "07_top"):
    a, _ = RANGES[shot]
    last = {}
    for f in range(a, a + 30):
        sc.frame_set(f)
        for n, (o, v) in who.items():
            w = (np.array(o.matrix_world) @ v.T).T[:, :3]
            kind = ("Ram " if n[0] in "BS" else "Hopper ") + n.split(".")[1][:-1] + " " + shot
            z = w[:, 2].min()
            sink[kind] = min(sink.get(kind, 9), z)
            k = w[:, 2].argmin()
            if n in last and "w" not in n.split(".")[1][:1]:
                p = last[n]
                if p[k, 2] < .012 and w[k, 2] < .012:
                    slip.setdefault(kind, []).append(np.hypot(*(w[k, :2] - p[k, :2])))
            last[n] = w
for k in sorted(sink):
    s = slip.get(k)
    print(f"{k:28s} lowest {sink[k]*100:6.1f} cm   planted drift " + (f"median {np.median(s)*100:4.1f}  max {np.max(s)*100:4.1f} cm/frame ({len(s)})" if s else "-"))
