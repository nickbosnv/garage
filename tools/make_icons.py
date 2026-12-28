"""Εικονίδια εφαρμογής (κοντέρ). Τρέχει μία φορά: python tools/make_icons.py"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGB", (S, S), "#2f3338")
d = ImageDraw.Draw(img)
d.arc((172, 212, 852, 892), 160, 380, fill="#f4f7fa", width=64)
d.arc((172, 212, 852, 892), 330, 380, fill="#ffc61a", width=64)
a = math.radians(312)
cx, cy = 512, 552
d.line((cx, cy, cx + 235 * math.cos(a), cy + 235 * math.sin(a)), fill="#f4f7fa", width=44)
d.ellipse((cx - 58, cy - 58, cx + 58, cy + 58), fill="#f4f7fa")
for size in (192, 512):
    img.resize((size, size), Image.LANCZOS).save(Path(__file__).parent.parent / f"garage/static/icon-{size}.png")
