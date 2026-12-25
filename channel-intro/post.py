"""Grades the Blender EXR frames (bloom, lens fringing, flash, glitch, tone map)
and encodes out/stinger.mp4 with ffmpeg, adding out/audio.wav when present.

    python post.py                 full encode
    python post.py --stills 10,45  write graded PNGs to out/preview/ instead
"""
import argparse
import math
import os
import subprocess

import bpy  # only used to read the EXR frames
import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FPS, T_CLASH, T_LOCK = 30, 1.5, 2.02
ap = argparse.ArgumentParser()
ap.add_argument('--src', default=os.path.join(HERE, 'out', 'exr'))
ap.add_argument('--stills', default='')
ap.add_argument('--exposure', type=float, default=1.0)
args = ap.parse_args()


def smooth(a, b, x):
    u = min(1.0, max(0.0, (x - a) / (b - a)))
    return u * u * (3 - 2 * u)


def hash01(a, b):
    s = math.sin(a * 127.1 + b * 311.7) * 43758.5453
    return s - math.floor(s)


def grade(img, f):
    """img: float32 BGR scene linear. Returns uint8 BGR."""
    t = f / FPS
    tc = t - T_CLASH
    h, w = img.shape[:2]
    k = h / 1080.0
    img = np.nan_to_num(np.clip(img, 0, 60))
    flash = 0.45 * math.exp(-tc * 12) if tc > 0 else 0.1 * smooth(T_CLASH - 0.12, T_CLASH, t)
    glitch = (1 - smooth(0.0, 0.14, t)) + 0.9 * smooth(T_LOCK - 0.06, T_LOCK, t) * (1 - smooth(T_LOCK + 0.02, T_LOCK + 0.12, t))
    if 2.6 < t < 2.66:
        glitch += 0.35

    # bloom: wide gaussians of the bright parts, added back
    small = cv2.resize(img, (w // 4, h // 4), interpolation=cv2.INTER_AREA)
    bright = np.maximum(small - 0.6, 0)
    bloom = np.zeros_like(small)
    for sigma, gain in ((2.5, 0.18), (8, 0.13), (26, 0.08)):
        bloom += cv2.GaussianBlur(bright, (0, 0), sigma * k) * gain
    haze = cv2.GaussianBlur(small, (0, 0), 40 * k) * 0.04
    img = img + cv2.resize(bloom + haze, (w, h), interpolation=cv2.INTER_LINEAR) * (1 + 1.5 * flash)

    # horizontal tearing
    if glitch > 0.01:
        bands = 34
        for b in range(bands):
            hv = hash01(b, f)
            if hv > 0.62:
                y0, y1 = b * h // bands, (b + 1) * h // bands
                img[y0:y1] = np.roll(img[y0:y1], int((hv - 0.81) * 0.14 * glitch * w), axis=1)

    # lens fringing: scale red and blue around the centre
    ca = 0.0012 + 0.008 * flash + 0.004 * glitch
    out = img.copy()
    for ch, s in ((2, 1 + ca), (0, 1 - ca)):
        mat = np.array([[s, 0, (1 - s) * w / 2], [0, s, (1 - s) * h / 2]], dtype=np.float32)
        out[:, :, ch] = cv2.warpAffine(img[:, :, ch], mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    img = out

    img = img + np.array([0.65, 1.0, 0.45], dtype=np.float32) * flash * 0.9

    # vignette
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    rr = np.sqrt(((xx / w - 0.5) * 1.2) ** 2 + ((yy / h - 0.5) * 1.2) ** 2)
    img = img * (1 - 0.55 * rr ** 2.2)[:, :, None]

    # filmic shoulder: bright greens roll off toward white instead of clipping
    img = 1 - np.exp(-img * args.exposure * 1.15)
    lum = img.max(axis=2, keepdims=True)
    img = img + (lum - img) * (lum ** 8) * 0.35
    img = np.power(np.clip(img, 0, 1), 1 / 2.2)

    rng = np.random.default_rng(f)
    img = img + (rng.random((h, w, 1), dtype=np.float32) - 0.5) * 0.018
    power = smooth(0, 0.07, t)
    return (np.clip(img * power, 0, 1) * 255 + 0.5).astype(np.uint8)


def load(f):
    path = os.path.join(args.src, f'f{f:04d}.exr')
    if not os.path.exists(path):
        raise SystemExit(f'missing frame {path}')
    im = bpy.data.images.load(path)
    w, h = im.size
    px = np.empty(w * h * 4, dtype=np.float32)
    im.pixels.foreach_get(px)
    bpy.data.images.remove(im)
    return np.ascontiguousarray(px.reshape(h, w, 4)[::-1, :, 2::-1])  # flip rows, RGBA -> BGR


if args.stills:
    os.makedirs(os.path.join(HERE, 'out', 'preview'), exist_ok=True)
    for f in (int(x) for x in args.stills.split(',')):
        cv2.imwrite(os.path.join(HERE, 'out', 'preview', f'f{f:04d}.png'), grade(load(f), f))
else:
    frames = sorted(int(n[1:5]) for n in os.listdir(args.src) if n.endswith('.exr'))
    first = load(frames[0])
    h, w = first.shape[:2]
    audio = os.path.join(HERE, 'out', 'audio.wav')
    cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{w}x{h}', '-r', str(FPS), '-i', '-']
    if os.path.exists(audio):
        cmd += ['-i', audio, '-c:a', 'aac', '-b:a', '256k']
    cmd += ['-vf', 'crop=trunc(iw/2)*2:trunc(ih/2)*2', '-c:v', 'libx264', '-preset', 'slow', '-crf', '14', '-pix_fmt', 'yuv420p', '-t', str(len(frames) / FPS),
            '-movflags', '+faststart', os.path.join(HERE, 'out', 'stinger.mp4')]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in frames:
        ff.stdin.write(grade(load(f), f).tobytes())
    ff.stdin.close()
    ff.wait()
    print('wrote out/stinger.mp4')
