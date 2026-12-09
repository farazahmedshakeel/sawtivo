#!/usr/bin/env python3
"""Build the Sawtivo brand assets from the shape defined in brand.py.

Run before packaging:  python tools\\make_brand.py
Writes the Windows icon, the monogram, the wordmark lockups and the exact size
interface marks used by the app and the installer.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import brand  # noqa: E402

ACCENT_TOP = (26, 140, 105)
ACCENT_BOTTOM = (9, 86, 67)
INK = (14, 107, 82)
MINT = (69, 214, 166)
WHITE = (255, 255, 255)
MINT_PALE = (226, 251, 242)
TRANSPARENT = (0, 0, 0, 0)

ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
INTERFACE_SIZES = (20, 22, 24, 26, 28, 30, 32, 36, 40, 44, 48)
SUPERSAMPLE = 8


def squircle_mask(size: int, exponent: float = 4.2) -> Image.Image:
    """Superellipse mask: rounder than a rounded rectangle, softer than a circle."""
    span = np.arange(size, dtype=np.float32) + 0.5
    grid = (span / (size / 2.0)) - 1.0
    xx, yy = np.meshgrid(grid, grid)
    distance = np.abs(xx) ** exponent + np.abs(yy) ** exponent
    alpha = np.clip((1.0 - distance) * 26.0, 0.0, 1.0)
    mask = Image.new("L", (size, size), 0)
    mask.putdata((alpha.reshape(-1) * 255).astype(np.uint8).tolist())
    return mask


def vertical_gradient(size: int, top: tuple, bottom: tuple) -> Image.Image:
    column = np.linspace(top, bottom, size, dtype=np.float32)
    rows = np.repeat(column[:, None, :], size, axis=1)
    return Image.fromarray(rows.astype(np.uint8), "RGB").convert("RGBA")


def tile(size: int) -> Image.Image:
    """The icon plate: soft gradient, squircle edge, gentle inner light."""
    body = vertical_gradient(size, ACCENT_TOP, ACCENT_BOTTOM)
    body.putalpha(squircle_mask(size))

    # A quiet highlight along the top and a shadow along the bottom give the
    # plate depth without the hard outline that makes small icons look dated.
    shade = Image.new("RGBA", (size, size), TRANSPARENT)
    draw = ImageDraw.Draw(shade)
    band = max(2, size // 90)
    for step in range(band):
        alpha = int(26 * (1 - step / max(1, band)))
        draw.line((size * 0.16, step, size * 0.84, step), fill=(255, 255, 255, alpha))
        draw.line((size * 0.16, size - 1 - step, size * 0.84, size - 1 - step), fill=(0, 0, 0, alpha))
    shade.putalpha(Image.composite(shade.getchannel("A"), Image.new("L", (size, size), 0), squircle_mask(size)))
    return Image.alpha_composite(body, shade)


def mark_mask(size: int, box: float) -> Image.Image:
    """Anti-aliased mask of the S ribbon, drawn large and reduced."""
    big = size * SUPERSAMPLE
    layer = Image.new("L", (big, big), 0)
    draw = ImageDraw.Draw(layer)
    span = big * box
    origin = (big - span) / 2
    points, termini = brand.mark_geometry(span)
    draw.polygon(
        [(points[index] + origin, points[index + 1] + origin) for index in range(0, len(points), 2)],
        fill=255,
    )
    for cx, cy, reach in termini:
        draw.ellipse((origin + cx - reach, origin + cy - reach, origin + cx + reach, origin + cy + reach), fill=255)
    return layer.resize((size, size), Image.LANCZOS)


def mark(size: int, color: tuple, box: float = 0.99) -> Image.Image:
    layer = Image.new("RGBA", (size, size), TRANSPARENT)
    layer.putalpha(mark_mask(size, box))
    layer.paste(Image.new("RGBA", (size, size), color), (0, 0), layer)
    return layer


def app_icon(master: int) -> Image.Image:
    big = master * SUPERSAMPLE
    image = tile(big)
    white_mask = mark_mask(big, 0.515)
    ribbon = vertical_gradient(big, (255, 255, 255), MINT_PALE)
    ribbon.putalpha(white_mask)
    image = Image.alpha_composite(image, ribbon)

    # Mint dot: the moment an answer arrives. Drawn soft, not as a hard disc.
    dot = Image.new("RGBA", (big, big), TRANSPARENT)
    radius = big * 0.045
    cx, cy = big * 0.792, big * 0.216
    glow = big * 0.014
    ImageDraw.Draw(dot).ellipse(
        (cx - radius - glow, cy - radius - glow, cx + radius + glow, cy + radius + glow),
        fill=MINT + (52,),
    )
    ImageDraw.Draw(dot).ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=MINT + (255,))
    image = Image.alpha_composite(image, dot)
    return image.resize((master, master), Image.LANCZOS)


def wordmark(height: int, mark_color: tuple, text_color: tuple, font_path: str) -> Image.Image:
    big = height * SUPERSAMPLE
    mark_size = int(big * 0.80)
    glyph = mark(mark_size, mark_color)
    try:
        font = ImageFont.truetype(font_path, int(big * 0.52))
    except OSError:
        font = ImageFont.load_default()
    letters = "SAWTIVO"
    tracking = int(big * 0.035)
    widths = [ImageDraw.Draw(Image.new("RGBA", (1, 1))).textlength(letter, font=font) for letter in letters]
    text_width = int(sum(widths) + tracking * (len(letters) - 1))
    gap = int(big * 0.20)
    canvas = Image.new("RGBA", (mark_size + gap + text_width + 4, big), TRANSPARENT)
    canvas.alpha_composite(glyph, (0, int((big - mark_size) / 2)))
    draw = ImageDraw.Draw(canvas)
    cursor = mark_size + gap
    ascent, descent = font.getmetrics()
    baseline = int((big - (ascent + descent)) / 2) + ascent
    for letter, width in zip(letters, widths):
        draw.text((cursor, baseline), letter, font=font, fill=text_color, anchor="ls")
        cursor += width + tracking
    return canvas.resize(
        (max(1, canvas.size[0] // SUPERSAMPLE), max(1, canvas.size[1] // SUPERSAMPLE)), Image.LANCZOS
    )


def main() -> int:
    out_dir = os.path.join(ROOT, "assets")
    os.makedirs(out_dir, exist_ok=True)

    masters = {size: app_icon(size) for size in ICON_SIZES}
    masters[256].save(os.path.join(out_dir, "sawtivo.ico"), format="ICO",
                      sizes=[(size, size) for size in ICON_SIZES],
                      append_images=[masters[size] for size in ICON_SIZES if size != 256])
    app_icon(512).save(os.path.join(out_dir, "sawtivo.png"))

    for size in INTERFACE_SIZES:
        mark(size, INK + (255,)).save(os.path.join(out_dir, f"mark-light-{size}.png"))
        mark(size, MINT + (255,)).save(os.path.join(out_dir, f"mark-dark-{size}.png"))

    mark(512, INK + (255,)).save(os.path.join(out_dir, "mark-light.png"))
    mark(512, MINT + (255,)).save(os.path.join(out_dir, "mark-dark.png"))

    font_path = r"C:\Windows\Fonts\seguisb.ttf"
    if not os.path.isfile(font_path):
        font_path = r"C:\Windows\Fonts\segoeuib.ttf"
    wordmark(160, INK + (255,), (15, 22, 19, 255), font_path).save(os.path.join(out_dir, "wordmark-light.png"))
    wordmark(160, MINT + (255,), (237, 242, 239, 255), font_path).save(os.path.join(out_dir, "wordmark-dark.png"))
    print("brand assets written to", out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
