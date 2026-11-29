"""Build the ST7796 artwork and a native-resolution preview from the dashboard assets."""

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps


HERE = Path(__file__).resolve().parent
ASSETS = HERE.parents[1] / "design-preview"
SKETCH = HERE.parent / "CampusBinDisplay"
WIDTH, HEIGHT, HERO = 480, 320, 214
SCALE = 2
FOOTER = "#142b23"
INK = "#ecf3db"
MUTED = "#b6c9b2"
SLOTS = (20, 134, 248, 362)
MATERIALS = ("Metal", "Plastic", "Paper", "General waste")
FILLS = ("#a8c9b3", "#86cbbb", "#c8d987", "#e5bb84")
SAMPLES = (68, 32, 52, 19)
# Keys follow the DisplayScreen enum in the sketch. Sprite indices follow the web atlas.
SCREENS = [
    ("ready", "Sorting station", "Ready to sort", "Place one item in view.", None),
    ("checking", "Recognizing item", "Checking item", "Hold it steady for a moment.", None),
    ("metal", "Suggested bin", "Metal", "Cans, tins, foil and metal lids.", 1),
    ("plastic", "Suggested bin", "Plastic", "Bottles, tubs and clear plastic.", 2),
    ("paper", "Suggested bin", "Paper", "Sheets, boxes and cardboard.", 0),
    ("general", "Suggested bin", "General waste", "Food scraps and mixed waste.", 3),
    ("review", "Multiple items", "One at a time", "Leave a single item in view.", None),
]


def rgb(color):
    return tuple(bytes.fromhex(color.lstrip("#")))


def font(size, weight=500, family="instrument-sans-latin-variable"):
    face = ImageFont.truetype(str(ASSETS / (family + ".woff2")), round(size * SCALE))
    face.set_variation_by_axes([weight])
    return face


def write(draw, x, y, words, size, weight, color, anchor="lt"):
    draw.text((round(x * SCALE), round(y * SCALE)), words, font=font(size, weight),
              fill=color, anchor=anchor, stroke_width=0)


def overline(draw, top, words):
    x = 20 * SCALE
    face = font(10.5, 700)
    for letter in words.upper():
        draw.text((round(x), top * SCALE), letter, font=face, anchor="lt", fill="#d6edaa")
        x += face.getlength(letter) + 1.3 * SCALE


def photo_background(key):
    w, h = WIDTH * SCALE, HERO * SCALE
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x /= w
    y /= h
    # Broad light across the right half gives chrome, clear PET and pale paper a silhouette.
    light = np.exp(-(((x - .79) / .53) ** 2 + ((y - .59) / .92) ** 2))
    light = np.clip(.06 + .90 * light - .06 * y, 0, 1)[..., None]
    night, moss = np.array([12, 32, 25]), np.array([85, 110, 73])
    surface = night + (moss - night) * light
    if key in ("ready", "checking", "review"):
        photo = Image.open(ASSETS / "campus-collection.webp").convert("RGB")
        photo = ImageOps.fit(photo, (w, h), centering=(.61, .50))
        pixels = np.asarray(photo, dtype=np.float32)
        ramp = np.clip((x - .30) / .44, 0, 1)
        ramp = ramp * ramp * (3 - 2 * ramp)
        alpha = (ramp * (.86 if key == "ready" else .63)
                 * (.32 + .68 * np.sin(np.pi * np.clip((y + .05) / 1.16, 0, 1)) ** .56))[..., None]
        surface = surface * (1 - alpha) + pixels * alpha
    else:
        foliage = Image.open(ASSETS / "forest-canopy.webp").convert("RGB")
        foliage = ImageOps.fit(foliage, (w, h), centering=(.68, .48)).filter(ImageFilter.GaussianBlur(4 * SCALE))
        alpha = (.04 + .10 * x ** 1.5)[..., None]
        surface = surface * (1 - alpha) + np.asarray(foliage) * alpha
    # Feather the lower edge into the readout, without a panel outline.
    fade = (np.clip((y - .80) / .20, 0, 1) ** 1.5)[..., None]
    surface = surface * (1 - fade) + np.array(rgb(FOOTER)) * fade
    return Image.fromarray(np.clip(surface, 0, 255).astype(np.uint8))


def place_avatar(image, index):
    atlas = Image.open(ASSETS / "waste-avatars.webp").convert("RGBA")
    col, row = index % 2 * 256, index // 2 * 256
    cutout = atlas.crop((col, row, col + 256, row + 256))
    cutout = cutout.crop(cutout.getchannel("A").getbbox())
    cutout.thumbnail((round(143 * SCALE), round(137 * SCALE)), Image.Resampling.LANCZOS)
    center, bottom = 365 * SCALE, 190 * SCALE
    shadow = Image.new("RGBA", image.size)
    half_width = int(cutout.width * .44)
    ImageDraw.Draw(shadow).ellipse((center - half_width, bottom - 5 * SCALE,
                                    center + half_width, bottom + 6 * SCALE), fill=(5, 16, 10, 125))
    shadow = shadow.filter(ImageFilter.GaussianBlur(5 * SCALE))
    image.paste(shadow, (0, 0), shadow)
    image.paste(cutout, (center - cutout.width // 2, bottom - cutout.height), cutout)


def artwork(screen):
    key, eyebrow, title, hint, index = screen
    image = Image.new("RGB", (WIDTH * SCALE, HEIGHT * SCALE), FOOTER)
    image.paste(photo_background(key), (0, 0))
    if index is not None:
        place_avatar(image, index)
    draw = ImageDraw.Draw(image)
    logo = Image.open(ASSETS / "campus-mark.png").convert("RGBA")
    mask = logo.getchannel("A")
    mask = mask.crop(mask.getbbox()).resize((20 * SCALE, 20 * SCALE), Image.Resampling.LANCZOS)
    image.paste(rgb("#cfe894"), (20 * SCALE, 16 * SCALE), mask)
    write(draw, 48, 19, "Campus Waste", 16, 650, INK)
    write(draw, 460, 20, "B01  /  Cafeteria", 13, 600, "#f1f5df", "rt")
    # The key line sits under the masthead only. The hero blends into the footer.
    draw.line((20*SCALE, 49*SCALE, 460*SCALE, 49*SCALE), fill="#627759", width=1)
    overline(draw, 82, eyebrow)
    size = 57 if key in ("metal", "paper", "plastic") else 40 if key == "general" else 41
    write(draw, 18, 103, title, size, 650, "#f4f5df")
    write(draw, 20, 169, hint, 16, 500, "#d7e6cd")
    write(draw, 20, 226, "Available space", 15, 650, INK)
    for x, label in zip(SLOTS, MATERIALS):
        write(draw, x, 251, label, 13, 550, MUTED)
    return image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)


def mask_text(text, size, weight, box, align):
    mask = Image.new("L", (box[0] * SCALE, box[1] * SCALE))
    draw = ImageDraw.Draw(mask)
    face = font(size, weight)
    draw.text((mask.width if align == "r" else 0, (8 if text == "–" else 0) * SCALE), text,
              font=face, fill=255, anchor=align + "t")
    return mask.resize(box, Image.Resampling.LANCZOS)


def hex_lines(raw, indent="  "):
    return "\n".join(indent + ",".join(f"0x{v:02x}" for v in raw[start:start+20]) + ","
                     for start in range(0, len(raw), 20))


def hardware_preview(jpeg, glyphs, tag):
    # Decode the same JPEG and composite the same glyph masks as the sketch.
    image = Image.open(io.BytesIO(jpeg)).convert("RGB")
    image.paste(rgb("#a9ba9f"), (392, 226), tag)
    draw = ImageDraw.Draw(image)
    for x, value, color in zip(SLOTS, SAMPLES, FILLS):
        for column, ch in enumerate(str(value) + "%"):
            image.paste(rgb(INK), (x + 15 * column, 267), glyphs["0123456789%–".index(ch)])
        draw.rectangle((x, 300, x + 95, 304), fill="#30483d")
        draw.rectangle((x, 300, x + (96 * value + 50) // 100 - 1, 304), fill=color)
    # ST7796 runs with RGB565 color in this design.
    a = np.asarray(image)
    quant = np.empty_like(a)
    for c, shift in enumerate((3, 2, 3)):
        reduced = a[:, :, c] >> shift
        quant[:, :, c] = (reduced << shift) | (reduced >> (8 - 2 * shift))
    return Image.fromarray(quant)


def main():
    SKETCH.mkdir(exist_ok=True)
    glyphs = [mask_text(ch, 17 if ch == "%" else 23, 620, (15, 26), "l") for ch in "0123456789%–"]
    tag = mask_text("Demo data", 11.5, 550, (68, 14), "r")
    parts = ["// Generated by firmware/display-art/render.py", "#pragma once", "#include <Arduino.h>",
             "namespace CampusDisplayArt {", "struct Jpeg { const uint8_t *data; size_t size; };"]
    frames = {}
    for screen in SCREENS:
        jpg = io.BytesIO()
        artwork(screen).save(jpg, format="JPEG", quality=93, subsampling=0, optimize=True)
        key, raw = screen[0], jpg.getvalue()
        frames[key] = hardware_preview(raw, glyphs, tag)
        parts.append(f"static const uint8_t {key}[] PROGMEM = {{\n{hex_lines(raw)}\n}};")
    parts.append("static const Jpeg screens[] = {" + ", ".join("{"+s[0]+", sizeof("+s[0]+")}" for s in SCREENS) + "};")
    parts.append("static const uint8_t glyphs[12][26][15] PROGMEM = {\n" +
                 ",\n".join("{\n" + hex_lines(mask.tobytes()) + "\n}" for mask in glyphs) + "\n};")
    parts.append("static const uint8_t demoTag[14][68] PROGMEM = {\n" + hex_lines(tag.tobytes()) + "\n};")
    parts.append("}  // namespace CampusDisplayArt\n")
    header = SKETCH / "CampusDisplayArt.h"
    contents = "\n\n".join(parts)
    if not header.exists() or header.read_text(encoding="ascii") != contents:
        header.write_text(contents, encoding="ascii")

    # Side-by-side actual display pixels for inspecting the idle and material states.
    sheet = Image.new("RGB", (WIDTH * 2 + 12, HEIGHT), "#0c1e17")
    sheet.paste(frames["ready"], (0, 0))
    sheet.paste(frames["metal"], (WIDTH + 12, 0))
    sheet.save(HERE / "preview.png", optimize=True)

    sequence = [frames[k] for result in ("metal", "plastic", "paper", "general", "review")
                for k in ("ready", "checking", result)]
    sequence[0].save(HERE / "demo.webp", save_all=True, append_images=sequence[1:],
                     duration=[2800, 1500, 3800] * 5, loop=0, lossless=True, method=4)


if __name__ == "__main__":
    main()
