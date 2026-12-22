"""Draw Nyenz Automation Agent's icon: two windows on a petrol tile and the agent's yellow pointer working in the front one.
Run from the repo root:  python packaging/make_icon.py   (needs Pillow; not a runtime dependency)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "icons"
TILE_TOP, TILE_BOTTOM = (0x1F, 0x66, 0x62), (0x0A, 0x2E, 0x2C)
YELLOW, LIGHT, SHADE = (0xFF, 0xC6, 0x2E), (0xF4, 0xF8, 0xF6), (0x0A, 0x2E, 0x2C)
S = 1024  # drawn large, then scaled down for crisp edges


def tile() -> Image.Image:
    grad = Image.new("RGB", (S, S))
    px = grad.load()
    for y in range(S):
        t = y / (S - 1)
        row = tuple(round(a + (b - a) * t) for a, b in zip(TILE_TOP, TILE_BOTTOM, strict=True))
        for x in range(S):
            px[x, y] = row
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((40, 40, S - 40, S - 40), radius=210, fill=255)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    # faint light edge just inside the tile, brightest at the top (the "glass edge")
    edge = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(edge).rounded_rectangle((52, 52, S - 52, S - 52), radius=198, outline=(255, 255, 255, 46), width=6)
    fade = Image.linear_gradient("L").resize((S, S)).point(lambda v: 255 - v)
    edge.putalpha(Image.composite(edge.getchannel("A"), Image.new("L", (S, S), 0), fade))
    return Image.alpha_composite(img, edge)


def mark(img: Image.Image) -> Image.Image:
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((210, 236, 650, 586), radius=54, outline=(*LIGHT, 150), width=40)  # the window behind
    d.rounded_rectangle((352, 372, 828, 760), radius=58, fill=(*SHADE, 255))
    d.rounded_rectangle((372, 392, 808, 740), radius=50, fill=LIGHT)  # the window in front
    d.rounded_rectangle((372, 392, 808, 478), radius=50, fill=(0xB9, 0xCD, 0xC8))
    d.rectangle((372, 440, 808, 478), fill=(0xB9, 0xCD, 0xC8))
    tip = (560, 540)
    shape = [(0, 0), (0, 286), (72, 220), (122, 330), (182, 303), (133, 196), (230, 190)]
    points = [(tip[0] + x, tip[1] + y) for x, y in shape]
    d.line([*points, points[0], points[1]], fill=SHADE, width=62, joint="curve")
    for x, y in points:
        d.ellipse((x - 31, y - 31, x + 31, y + 31), fill=SHADE)
    d.polygon(points, fill=YELLOW)
    return Image.alpha_composite(img, layer)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    art = mark(tile())
    art.resize((512, 512), Image.LANCZOS).save(OUT / "agent.png")
    art.resize((256, 256), Image.LANCZOS).save(OUT / "agent-256.png")
    art.save(OUT / "agent.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    art.resize((256, 256), Image.LANCZOS).save(OUT.parent.parent / "nyenz_agent" / "ui" / "icon.png")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
