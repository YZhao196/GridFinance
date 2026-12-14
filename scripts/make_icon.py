"""Draw the app icon: a dot grid with a rising line, on the app's dark canvas.

Run with Pillow available (the Windows build venv has it). Writes windows/GridFinance.ico,
a 256px PNG used by the Inno Setup wizard, and a 1024px PNG the macOS build turns into an
``.icns``.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "windows"

BG = "#161616"
BORDER = "#2b2b2b"
DOT = "#525252"
LINE = "#6fdc8c"
NODE = "#f4f4f4"


def draw(size: int = 1024) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    s = size / 256  # everything below is written for a 256px canvas

    radius = int(56 * s)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=BG)
    draw.rounded_rectangle((1, 1, size - 2, size - 2), radius=radius - 1,
                           outline=BORDER, width=max(1, int(2 * s)))

    # The dot grid: 5 x 5, sitting behind the chart like the canvas.
    for i in range(5):
        for j in range(5):
            cx, cy = (44 + i * 42) * s, (46 + j * 42) * s
            r = 2.6 * s
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=DOT)

    points = [(54, 172), (98, 140), (138, 152), (180, 104), (206, 88)]
    pts = [(x * s, y * s) for x, y in points]
    width = max(2, int(10 * s))
    draw.line(pts, fill=LINE, width=width, joint="curve")
    r = 7 * s
    for x, y in pts:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=NODE, outline=BG,
                     width=max(2, int(3 * s)))
    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = draw()
    base.resize((256, 256), Image.LANCZOS).save(OUT / "GridFinance.png")
    base.save(OUT / "GridFinance-1024.png")
    base.save(OUT / "GridFinance.ico",
              sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"wrote {OUT / 'GridFinance.ico'}, {OUT / 'GridFinance.png'} "
          f"and {OUT / 'GridFinance-1024.png'}")


if __name__ == "__main__":
    main()
