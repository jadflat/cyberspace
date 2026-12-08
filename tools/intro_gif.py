"""Render the opening as a GIF: python tools/intro_gif.py [out] [fps] [seconds]

The panel size is the device's own screen, so the GIF is 1:1 pixels. Frames are
rendered in order (the intro carries its rain state from one frame to the next).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image

import intro

out = sys.argv[1] if len(sys.argv) > 1 else os.path.join("screenshots", "intro.gif")
fps = float(sys.argv[2]) if len(sys.argv) > 2 else 10
secs = float(sys.argv[3]) if len(sys.argv) > 3 else intro.LENGTH

i = intro.Intro(320, 170, layout="panel", end=secs)
frames = []
for k in range(int(secs * fps)):
    im = i.frame(k / fps)
    frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=64))
frames[0].save(out, save_all=True, append_images=frames[1:], duration=int(1000 / fps),
               loop=0, optimize=True, disposal=1)
print("%s: %d frames, %.1f s, %d bytes" % (out, len(frames), len(frames) / fps, os.path.getsize(out)))
