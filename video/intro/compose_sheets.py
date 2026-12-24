"""Lay the design_sheet.py views and in-shot stills out as sheets.

    python compose_sheets.py viewsdir stillsdir outdir      (needs pillow)
"""
import glob
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
views, stills, out = sys.argv[1:]
os.makedirs(out, exist_ok=True)
BG, INK, PAD = (150, 156, 160), (18, 26, 28), 40


def font(s):
    return ImageFont.truetype(os.path.join(HERE, "fonts", "BarlowCondensed-Bold.ttf"), s)


def put(im, name, x, y, size):
    v = Image.open(os.path.join(views, name + ".png")).convert("RGBA").resize((size, size), Image.LANCZOS)
    im.paste(v, (x, y), v)


def row(who, title):
    im = Image.new("RGB", (2240, 990), BG)
    d = ImageDraw.Draw(im)
    put(im, who + "_hero", 40, 60, 900)
    put(im, who + "_head", 1640, 500, 480)
    for v, x, y in (("front", 940, 40), ("side", 1080, 500), ("back", 1640, 40)):
        put(im, f"{who}_{v}", x, y, 480)
    d.text((PAD, 24), title, font=font(72), fill=INK)
    return im


def stack(rows, path):
    im = Image.new("RGB", (rows[0].width, sum(r.height for r in rows)), BG)
    y = 0
    for r in rows:
        im.paste(r, (0, y))
        y += r.height
    im.save(path)


stack([row("sergeant", "SERGEANT"), row("brother", "ASSAULT BROTHER")], f"{out}/designs_brothers.png")
stack([row("alpha", "ALPHA"), row("grunt", "ASSAULT GRUNT")], f"{out}/designs_grunts.png")
l = Image.open(f"{views}/lineup.png").convert("RGBA")
im = Image.new("RGB", l.size, BG)
im.paste(l, (0, 0), l)
im.save(f"{out}/designs_lineup.png")
fs = sorted(glob.glob(stills + "/*.png"))
im = Image.new("RGB", (1920, 540 * ((len(fs) + 1) // 2)))
for k, f in enumerate(fs):
    im.paste(Image.open(f).convert("RGB").resize((960, 540)), (k % 2 * 960, k // 2 * 540))
im.save(f"{out}/designs_in_shots.png")
