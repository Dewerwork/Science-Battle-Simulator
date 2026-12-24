# Intro video

The finished video is `science_battle_simulator_intro.mp4`.

20-second intro: 5 Assault Brothers against 10 Assault Grunts, 160 points each,
cutting to the title on the moment they collide. Timing and cameras are locked
(grey-box). The approved figures, the Ram and the Hopper, now run in it,
with dusk light, dust and sparks. The sound is synthesised by `sound.py`, cued from the picture (`cues.json`).

```bash
pip install bpy numpy scipy pillow opencv-python-headless
python build_greybox.py --designs out/charge.blend   # leave out --designs for the boxes
python check_feet.py out/charge.blend                # sinking or sliding feet
python check_pops.py                                  # joints that jump between frames
for i in 0 1 2 3; do python render.py out/charge.blend out/frames --shard $i/4 --width 960 --samples 12 --denoise & done; wait
python grade.py out/frames out/graded
python sound.py out/final.wav
python assemble.py out/graded out/final.wav out/charge.mp4   # --clean drops the labels
```

`bpy` 5.3 needs Python 3.13; `assemble.py` needs `ffmpeg`. `render.py` skips
frames that already exist, so empty `out/frames` after changing the scene.

Timing is the `SHOTS` table in `build_greybox.py`; the sound cues and labels
follow it. Where characters are is `stage()`; framing is `camera()`.

| File | What it holds |
|---|---|
| `ram3d.py`, `hopper3d.py` | the two models, with their leaders (Sergeant, Alpha) |
| `forge.py` | modelling toolkit they share |
| `motion.py` | picks the movement for each figure and shot; explains the channels |
| `motion_ram.py`, `motion_hopper.py`, `motion_clash.py` | the Ram, the Hopper, the leaders' close-ups and final leap |
| `motion_core.py` | sizes, formation, limb solving |
| `detail.py` | saw chain, banner, antennas, feelers, abdomen, quills |
| `look.py` | sky, haze, salt flat, wrecks, beacon, sun |
| `dust.py` | dust from the real footfalls, exhaust, sparks |
| `grade.py` | glow, contrast, vignette, grain on finished frames |
| `show_models.py`, `model_board.py` | review renders of the models |
| `concepts/` | the approved concept sketches |
| `characters.py`, `design_sheet.py`, `compose_sheets.py` | earlier designs, replaced; `characters.py` still supplies base materials |

`fonts/` holds Barlow Condensed under the SIL Open Font License (`OFL.txt`).
