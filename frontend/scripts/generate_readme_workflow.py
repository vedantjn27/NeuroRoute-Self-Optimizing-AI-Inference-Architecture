"""Render a factual NeuroRoute workflow PNG and a lightweight animated GIF.

Run from the repository root with the backend virtual environment's Python:
    backend/.venv/Scripts/python.exe frontend/scripts/generate_readme_workflow.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[2]
MEDIA = ROOT / "frontend" / "public" / "media"
W, H = 1600, 850
BG = (7, 12, 29)
WHITE = (245, 249, 255)
MUTED = (184, 198, 220)
CYAN = (48, 213, 245)
VIOLET = (172, 130, 255)
TEAL = (52, 222, 185)
GOLD = (250, 195, 103)
DIM = (59, 78, 110)
FONT_CANDIDATES = {
    False: (
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/Library/Fonts/Arial.ttf"),
    ),
    True: (
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/Library/Fonts/Arial Bold.ttf"),
    ),
}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES[bold]:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)


def label(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, size: int, color=WHITE, bold=False):
    draw.text((x, y), text, font=font(size, bold), fill=color)


def centered(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, text: str, size: int, color=WHITE, bold=False):
    bbox = draw.textbbox((0, 0), text, font=font(size, bold))
    label(draw, x + (w - (bbox[2] - bbox[0])) // 2, y, text, size, color, bold)


def card(draw: ImageDraw.ImageDraw, box, title, detail, accent, active=True):
    x, y, w, h = box
    line = accent if active else DIM
    draw.rounded_rectangle((x, y, x + w, y + h), radius=18, fill=(17, 27, 49), outline=line, width=3)
    draw.rounded_rectangle((x + 16, y + 17, x + 22, y + h - 17), radius=3, fill=line)
    label(draw, x + 39, y + 20, title, 25, WHITE, True)
    label(draw, x + 39, y + 61, detail, 17, MUTED)


def curve(draw: ImageDraw.ImageDraw, p0, p1, p2, p3, color, width=4):
    points = []
    for i in range(81):
        t = i / 80
        u = 1 - t
        points.append((
            round(u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]),
            round(u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]),
        ))
    draw.line(points, fill=color, width=width, joint="curve")
    angle = math.atan2(p3[1] - p2[1], p3[0] - p2[0])
    a = 12
    draw.polygon(
        [
            p3,
            (p3[0] - a * math.cos(angle - 0.45), p3[1] - a * math.sin(angle - 0.45)),
            (p3[0] - a * math.cos(angle + 0.45), p3[1] - a * math.sin(angle + 0.45)),
        ],
        fill=color,
    )


def render(active: str | None = None) -> Image.Image:
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    for x in range(38, W - 30, 40):
        d.line((x, 135, x, 810), fill=(16, 27, 47), width=1)
    for y in range(145, 811, 40):
        d.line((38, y, W - 38, y), fill=(16, 27, 47), width=1)

    label(d, 55, 29, "NEUROROUTE / REQUEST FLOW", 17, CYAN, True)
    label(d, 55, 57, "One request. The right amount of work.", 37, WHITE, True)
    label(d, 57, 110, "Paths are selected from live eligibility, policy, request signals, and available evidence.", 18, MUTED)

    # Connections are drawn behind nodes. The routed branch is highlighted in the GIF.
    core_on = active in (None, "input", "analyze", "route")
    curve(d, (244, 393), (272, 393), (285, 393), (315, 393), CYAN if core_on else DIM)
    curve(d, (554, 393), (586, 393), (606, 393), (636, 393), CYAN if active in (None, "route") else DIM)
    branches = [
        ("fast", 202, TEAL),
        ("knowledge", 393, VIOLET),
        ("complex", 584, GOLD),
    ]
    for name, y, accent in branches:
        on = active in (None, name)
        curve(d, (878, 393), (932, 393), (932, y), (986, y), accent if on else DIM)
        curve(d, (1258, y), (1295, y), (1300, y), (1333, y), accent if on else DIM)

    card(d, (52, 334, 192, 118), "Request", "Text / image / audio", CYAN, active in (None, "input"))
    card(d, (315, 334, 239, 118), "Analyze", "Policy + signals", CYAN, active in (None, "analyze"))
    card(d, (636, 334, 242, 118), "Route", "Eligible path", CYAN, active in (None, "route"))

    card(d, (986, 143, 272, 118), "Fast text", "Ranked eligible model", TEAL, active in (None, "fast"))
    card(d, (986, 334, 272, 118), "Knowledge", "Hybrid KB retrieval", VIOLET, active in (None, "knowledge"))
    card(d, (986, 525, 272, 118), "Complex", "Media / tools / check", GOLD, active in (None, "complex"))
    for y, detail, accent, key in [
        (143, "Answer + trace", TEAL, "fast"),
        (334, "Cited answer + trace", VIOLET, "knowledge"),
        (525, "Answer + trace", GOLD, "complex"),
    ]:
        card(d, (1333, y, 219, 118), "Output", detail, accent, active in (None, key))

    d.rounded_rectangle((52, 708, 1552, 794), radius=16, fill=(22, 27, 52), outline=(103, 116, 160), width=2)
    label(d, 77, 728, "REALTIME MODE", 18, CYAN, True)
    label(d, 282, 731, "Configured direct text call  →  response + single-call trace", 21, WHITE, True)
    label(d, 79, 765, "Preview plans without a provider call. Executed paths record observed attempts and measurements.", 16, MUTED)
    return im


def main():
    MEDIA.mkdir(parents=True, exist_ok=True)
    static_path = MEDIA / "readme-workflow.png"
    gif_path = MEDIA / "readme-workflow.gif"
    render().save(static_path, optimize=True)

    states = ["input", "analyze", "route", "fast", "knowledge", "complex", None]
    frames = [
        render(state).resize((1200, 638), Image.Resampling.LANCZOS)
        for state in states
    ]
    frames[0].save(
        gif_path,
        save_all=True,
        append_images=frames[1:],
        duration=[700, 650, 650, 850, 850, 850, 1200],
        loop=0,
        optimize=True,
        disposal=2,
    )
    print(f"Wrote {static_path} and {gif_path}")


if __name__ == "__main__":
    main()
