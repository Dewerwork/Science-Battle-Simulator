"""Lay the show_models.py renders out for review: python model_board.py dir"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

d = sys.argv[1]
font = lambda n: ImageFont.truetype(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "BarlowCondensed-Bold.ttf"), n)
g, W = 24, 2600
cw = (W - 5 * g) // 4
ch, ph = cw * 5 // 6, (W - 2 * g) // 2
im = Image.new("RGB", (W, g + ph + 2 * (110 + ch) + 60), (24, 26, 27))
dr = ImageDraw.Draw(im)
im.paste(Image.open(f"{d}/model_pair.png").convert("RGB").resize((W - 2 * g, ph), Image.LANCZOS), (g, g))
y = g + ph
for who, col in (("ram", (96, 205, 205)), ("hopper", (255, 138, 79))):
    dr.text((g, y + 20), who.upper(), font=font(76), fill=col)
    y += 110
    for k, v in enumerate(("hero", "head", "front", "back")):
        im.paste(Image.open(f"{d}/model_{who}_{v}.png").convert("RGB").resize((cw, ch), Image.LANCZOS), (g + k * (cw + g), y))
    y += ch
im.save(f"{d}/models_board.png")
