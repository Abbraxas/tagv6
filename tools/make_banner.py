"""Draws assets/banner.png (needs Pillow, not needed to run the bot). Run: python tools/make_banner.py"""
import os
import random
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "fonts", "Poppins-Bold.ttf")
U, W, H = 2, 1280, 640
random.seed(7)


def f(size):
    return ImageFont.truetype(FONT, size * U)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def blob(img, draw_fn, colour, blur, alpha):
    m = Image.new("L", img.size, 0)
    draw_fn(ImageDraw.Draw(m))
    m = m.filter(ImageFilter.GaussianBlur(blur * U)).point(lambda v: int(v * alpha))
    img.paste(Image.new("RGB", img.size, colour), (0, 0), m)


img = ImageOps.colorize(Image.linear_gradient("L").resize((W * U, H * U)), (16, 10, 44), (58, 24, 120))
blob(img, lambda m: m.ellipse((-200 * U, -160 * U, 560 * U, 520 * U), fill=255), (255, 90, 180), 120, 0.45)
blob(img, lambda m: m.ellipse((760 * U, 260 * U, 1400 * U, 800 * U), fill=255), (70, 210, 255), 130, 0.35)
d = ImageDraw.Draw(img)
for _ in range(70):                                         # soft stars
    x, y, r = random.randint(0, W * U), random.randint(0, H * U), random.choice((2, 3, 4)) * U
    d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255))
d = ImageDraw.Draw(img)

# big 3D "@"
font_at = f(430)
box = d.textbbox((0, 0), "@", font=font_at)
ax, ay = 70 * U - box[0], 105 * U - box[1]
for k in range(34, 0, -1):
    d.text((ax + k, ay + k), "@", font=font_at, fill=mix((190, 40, 140), (40, 6, 70), k / 34))
mask = Image.new("L", img.size, 0)
ImageDraw.Draw(mask).text((ax, ay), "@", font=font_at, fill=255)
face = ImageOps.colorize(Image.linear_gradient("L").resize(img.size), (255, 170, 215), (255, 72, 150))
img.paste(face, (0, 0), mask)
d = ImageDraw.Draw(img)

# title
for dx, dy, c in ((5, 6, (20, 0, 50)), (0, 0, (255, 255, 255))):
    d.text(((560 + dx) * U, (150 + dy) * U), "MENTION", font=f(112), fill=c)
    d.text(((560 + dx) * U, (262 + dy) * U), "EVERYONE", font=f(112), fill=c if c[0] < 100 else (130, 232, 255))
d.text((566 * U, 400 * U), "Tag your whole group, beautifully.", font=f(34), fill=(226, 214, 255))

# name chips
chips = [[("@everyone", (255, 120, 170)), ("@admins", (100, 220, 255)), ("@bots", (150, 255, 190))],
         [("@members", (255, 200, 100)), ("@voicechat", (190, 150, 255))]]
for row, items in enumerate(chips):
    x, y = 562, 462 + row * 76
    for text, col in items:
        w = int(d.textlength(text, font=f(30)) / U) + 74
        blob(img, lambda m, x=x, y=y, w=w: m.rounded_rectangle(((x + 3) * U, (y + 8) * U, (x + w + 3) * U, (y + 70) * U), 31 * U, fill=255), (0, 0, 0), 8, 0.55)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((x * U, y * U, (x + w) * U, (y + 62) * U), 31 * U, fill=col)
        d.ellipse(((x + 12) * U, (y + 12) * U, (x + 50) * U, (y + 50) * U), fill=mix(col, (0, 0, 0), 0.35))
        d.text(((x + 62) * U, (y + 14) * U), text, font=f(30), fill=(30, 12, 60))
        x += w + 16

os.makedirs(os.path.join(HERE, "..", "assets"), exist_ok=True)
img.resize((W, H), Image.LANCZOS).save(os.path.join(HERE, "..", "assets", "banner.png"), optimize=True)
print("saved")
