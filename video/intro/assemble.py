"""Join frames and sound, burning in shot name and timecode.

    python assemble.py framesdir sound.wav out.mp4
"""
import os
import subprocess
import sys

from build_greybox import FPS, HERE, RANGES

frames, wav, out = sys.argv[1:]
font = os.path.join(HERE, "fonts", "BarlowCondensed-Bold.ttf")
box = f"fontfile={font}:fontsize=h/22:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=6:y=h-th-14"
vf = [f"drawtext={box}:x=14:text='{n.replace('_', ' ').upper()}':enable='between(n,{a - 1},{b - 1})'"
      for n, (a, b) in RANGES.items()]
vf.append(f"drawtext={box}:x=w-tw-14:timecode='00\\:00\\:00\\:00':rate={FPS}")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", f"{frames}/%04d.png",
                "-i", wav, "-vf", ",".join(vf), "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True)
