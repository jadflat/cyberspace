"""The icon: an amber prompt on a small CRT (drawn here, not the site's logo).

Writes cz-cyberspace.png (128, launcher) and packaging/cyberspace.png (256, store)."""
import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))


def render(S):
    im = Image.new("RGBA", (128 * S, 128 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = lambda x0, y0, x1, y1, rad, c, **k: d.rounded_rectangle(
        (x0 * S, y0 * S, x1 * S, y1 * S), rad * S, fill=c, **k)
    r(4, 4, 124, 124, 24, (34, 30, 22, 255))
    r(18, 24, 110, 92, 10, (110, 98, 78, 255))
    r(25, 31, 103, 85, 6, (0, 0, 0, 255))
    r(44, 92, 84, 102, 2, (84, 74, 58, 255))
    r(34, 102, 94, 108, 3, (110, 98, 78, 255))
    A = (239, 190, 100, 255)
    d.line([(36 * S, 44 * S), (50 * S, 56 * S), (36 * S, 68 * S)], fill=A, width=5 * S, joint="curve")
    r(56, 66, 78, 71, 1, A)
    d.line([(58 * S, 45 * S), (92 * S, 45 * S)], fill=(120, 96, 52, 255), width=3 * S)
    return im


render(4).resize((128, 128), Image.LANCZOS).save(os.path.join(HERE, "cz-cyberspace.png"))
os.makedirs(os.path.join(HERE, "packaging"), exist_ok=True)
render(8).resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "packaging", "cyberspace.png"))
print("wrote cz-cyberspace.png (128) and packaging/cyberspace.png (256)")
