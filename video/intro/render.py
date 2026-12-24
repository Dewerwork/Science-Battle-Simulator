"""Render frames of a .blend with Cycles on the CPU.

    python render.py scene.blend outdir --shard 0/4 [--frames 1,50,90] [--width 1280] [--samples 8] [--denoise] [--sharp]

Run one process per core with --shard i/n. Frames already on disk are skipped.
"""
import argparse
import os

import bpy

ap = argparse.ArgumentParser()
ap.add_argument("blend")
ap.add_argument("outdir")
ap.add_argument("--shard", default="0/1")
ap.add_argument("--frames")
ap.add_argument("--width", type=int, default=1280)
ap.add_argument("--samples", type=int, default=8)
ap.add_argument("--denoise", action="store_true")
ap.add_argument("--sharp", action="store_true", help="no motion blur")
a = ap.parse_args()
i, n = map(int, a.shard.split("/"))

bpy.ops.wm.open_mainfile(filepath=os.path.abspath(a.blend))
sc = bpy.context.scene
r = sc.render
r.engine = "CYCLES"
sc.cycles.samples = a.samples
sc.cycles.use_adaptive_sampling = False
sc.cycles.max_bounces, sc.cycles.transparent_max_bounces = 1, 40
r.use_motion_blur, r.motion_blur_shutter, r.motion_blur_position = not a.sharp, .22, "START"
sc.cycles.sample_clamp_direct = sc.cycles.sample_clamp_indirect = 1.5   # no speckles round the glows
sc.cycles.use_denoising = a.denoise
r.resolution_x, r.resolution_y = a.width, a.width * 9 // 16
r.use_persistent_data = True
r.image_settings.file_format, r.image_settings.color_depth = "PNG", "16"      # grade.py wants the headroom
if n > 1:
    r.threads_mode, r.threads = "FIXED", 1
frames = [int(x) for x in a.frames.split(",")] if a.frames else range(sc.frame_start, sc.frame_end + 1)
cams = sorted((m.frame, m.camera) for m in sc.timeline_markers)
for f in list(frames)[i::n]:
    path = os.path.join(os.path.abspath(a.outdir), f"{f:04d}.png")
    if os.path.exists(path):
        continue
    sc.frame_set(f)
    sc.camera = [c for s, c in cams if s <= f][-1]
    r.filepath = path
    bpy.ops.render.render(write_still=True)
