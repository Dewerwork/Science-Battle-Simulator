"""Finish rendered frames: glow round lights and sun, soft contrast, vignette, grain.

    python grade.py framesdir outdir [frame,frame ...]

Title frames only get the glow. Frames already graded are skipped.
"""
import os
import sys

import cv2
import numpy as np

from build_greybox import RANGES


def blur(x, s):
    k = max(1, int(s / 3))          # wide blurs on a small copy
    small = cv2.resize(x, None, fx=1 / k, fy=1 / k, interpolation=cv2.INTER_AREA)
    return cv2.resize(cv2.GaussianBlur(small, (0, 0), s / k), x.shape[1::-1], interpolation=cv2.INTER_LINEAR)


def grade(img, f):
    h, w = img.shape[:2]
    x = img.astype(np.float32) / (65535 if img.dtype == np.uint16 else 255)
    lin = x ** 2.2
    hot = lin * np.clip((lin.max(2, keepdims=True) - .55) / .45, 0, 1)
    lin += blur(hot, w * .004) * .35 + blur(hot, w * .016) * .22 + blur(hot, w * .06) * .20
    x = np.clip(lin, 0, None) ** (1 / 2.2)
    x = np.where(x > .82, .82 + .18 * np.tanh((x - .82) / .18), x)
    if f >= RANGES["10_title"][0]:
        return x
    y = x @ np.float32([.0722, .7152, .2126])
    y = y[..., None]
    x = y + (x - y) * 1.06
    x += (np.float32([.020, .004, -.010]) * (1 - y) ** 3)            # b, g, r: cool shadows
    x = x + .10 * (x - .42) * (1 - np.abs(2 * x - 1))                 # gentle S-curve
    v, u = np.mgrid[-1:1:h * 1j, -1:1:w * 1j].astype(np.float32)
    x *= (1 - .20 * np.clip((u * u * .8 + v * v * .55) - .25, 0, 1))[..., None]
    g = np.random.default_rng(f).normal(0, 1, (h, w)).astype(np.float32)
    return x + (cv2.GaussianBlur(g, (0, 0), .6) * .016 * (1 - .5 * y[..., 0]))[..., None]


if __name__ == "__main__":
    src, out = sys.argv[1:3]
    os.makedirs(out, exist_ok=True)
    names = [f"{int(f):04d}.png" for f in sys.argv[3].split(",")] if len(sys.argv) > 3 else sorted(n for n in os.listdir(src) if n.endswith(".png"))
    for n in names:
        if not os.path.exists(f"{out}/{n}"):
            y = grade(cv2.imread(f"{src}/{n}", cv2.IMREAD_UNCHANGED)[..., :3], int(n[:4]))
            cv2.imwrite(f"{out}/{n}", (np.clip(y, 0, 1) * 255 + .5).astype(np.uint8))
