# Intro video

20-second intro: 5 Assault Brothers against 10 Assault Grunts, 160 points each,
cutting to the title on the moment they collide. This stage is the grey-box:
boxes only, for judging timing and cameras.

```bash
pip install bpy numpy
python build_greybox.py out/greybox.blend
for i in 0 1 2 3; do python render.py out/greybox.blend out/frames --shard $i/4 --width 960 --samples 8 & done; wait
python sound.py out/guide.wav
python assemble.py out/frames out/guide.wav out/greybox.mp4
```

`bpy` 5.3 needs Python 3.13; `assemble.py` needs `ffmpeg`. `render.py` skips
frames that already exist, so empty `out/frames` after changing the scene.

Timing is the `SHOTS` table in `build_greybox.py`; the sound cues and labels
follow it. Where characters are is `stage()`; framing is `camera()`.

`fonts/` holds Barlow Condensed under the SIL Open Font License (`OFL.txt`).
