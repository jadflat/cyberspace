"""Preview script: render intro frames at specified times for both panel (320x170) and HDMI (1920x1080).

Renders t = 0.5, 3, 8, 14, 20, 25 and 27.5 s into PNGs in intro_preview/.
No audio device required: forces the sound timeline using intro.py's span-independent logic.
"""
import os, sys

# Add the project root (where intro.py lives) to the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image
import intro

W, H = 320, 170     # panel
W2, H2 = 1920, 1080  # HDMI

timestamps = [0.5, 3.0, 8.0, 14.0, 20.0, 25.0, 27.5]

os.makedirs("intro_preview", exist_ok=True)

for t in timestamps:
    # Panel frame
    i_panel = intro.Intro(W, H, layout="panel", end=26.8)
    im_panel = i_panel.frame(t)
    im_panel.save(f"intro_preview/panel_t{t:.1f}.png")

    # HDMI frame
    i_hdmi = intro.Intro(W2, H2, layout="hdmi", end=26.8)
    im_hdmi = i_hdmi.frame(t)
    im_hdmi.save(f"intro_preview/hdmi_t{t:.1f}.png")

print("Preview PNGs written to intro_preview/")
for t in timestamps:
    p = f"intro_preview/panel_t{t:.1f}.png"
    h = f"intro_preview/hdmi_t{t:.1f}.png"
    import os
    po = os.path.getsize(p) if os.path.exists(p) else 0
    ho = os.path.getsize(h) if os.path.exists(h) else 0
    print(f"  t={t:5.1f} panel={po:6} bytes  hdmi={ho:6} bytes")