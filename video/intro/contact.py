"""Contact sheet of rendered frames: python contact.py framesdir out.png cols 1,50,90"""
import sys

from PIL import Image, ImageDraw

d, out, cols, fr = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4].split(",")
ims = [Image.open(f"{d}/{int(f):04d}.png").convert("RGB") for f in fr]
w, h = ims[0].size
s = Image.new("RGB", (cols * w, -(-len(ims) // cols) * h))
for k, (f, i) in enumerate(zip(fr, ims)):
    ImageDraw.Draw(i).text((6, 4), f, fill=(255, 255, 0))
    s.paste(i, (k % cols * w, k // cols * h))
s.save(out)
