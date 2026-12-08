"""Generate the layered NeuroRoute architecture PNG using Pillow.

Run from the repository root:
    backend/.venv/Scripts/python.exe frontend/scripts/generate_architecture_diagram.py
On macOS/Linux, use backend/.venv/bin/python instead.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "frontend" / "public" / "media" / "architecture-diagram.png"
SCALE = 2
WIDTH, HEIGHT = 1500, 1340

BG_TOP = (7, 13, 31)
BG_BOTTOM = (9, 10, 27)
SURFACE = (12, 23, 42)
SURFACE_2 = (13, 28, 49)
SURFACE_3 = (17, 22, 45)
WHITE = (245, 249, 255)
SOFT = (186, 203, 221)
FAINT = (120, 146, 173)
CYAN = (49, 207, 245)
TEAL = (58, 223, 183)
YELLOW = (246, 205, 91)
PINK = (255, 82, 169)
PURPLE = (165, 145, 255)

FONT_NORMAL = Path("C:/Windows/Fonts/segoeui.ttf")
FONT_BOLD = Path("C:/Windows/Fonts/segoeuib.ttf")


def s(value: int | float) -> int:
    return round(value * SCALE)


def rect(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    return s(x), s(y), s(x + w), s(y + h)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_NORMAL
    if path.exists():
        return ImageFont.truetype(str(path), s(size))
    return ImageFont.truetype(
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", s(size)
    )


image = Image.new("RGB", (s(WIDTH), s(HEIGHT)), BG_TOP)
draw = ImageDraw.Draw(image)
for y in range(image.height):
    t = y / image.height
    color = tuple(round(a * (1 - t) + b * t) for a, b in zip(BG_TOP, BG_BOTTOM))
    draw.line((0, y, image.width, y), fill=color)
draw = ImageDraw.Draw(image)


def text(x: int, y: int, value: str, size: int = 16, color=WHITE, bold=False):
    draw.text((s(x), s(y)), value, font=font(size, bold), fill=color)


def centered(x: int, y: int, width: int, value: str, size: int, color=WHITE, bold=False):
    bbox = draw.textbbox((0, 0), value, font=font(size, bold))
    text(x + (width - (bbox[2] - bbox[0]) / SCALE) / 2, y, value, size, color, bold)


def round_box(x: int, y: int, w: int, h: int, color, fill=SURFACE, radius=14, stroke=2):
    draw.rounded_rectangle(
        rect(x, y, w, h),
        radius=s(radius),
        fill=fill,
        outline=color,
        width=s(stroke),
    )


def arrow(x1: int, y1: int, x2: int, y2: int, color=CYAN, width=2):
    draw.line((s(x1), s(y1), s(x2), s(y2)), fill=color, width=s(width))
    if x1 == x2:
        sign = 1 if y2 > y1 else -1
        points = [(x2, y2), (x2 - 6, y2 - sign * 9), (x2 + 6, y2 - sign * 9)]
    else:
        sign = 1 if x2 > x1 else -1
        points = [(x2, y2), (x2 - sign * 9, y2 - 6), (x2 - sign * 9, y2 + 6)]
    draw.polygon([(s(x), s(y)) for x, y in points], fill=color)


def dashed(x1: int, y1: int, x2: int, y2: int, color=TEAL):
    if y1 == y2:
        direction = 1 if x2 > x1 else -1
        for x in range(x1, x2, 16 * direction):
            end = x + 9 * direction
            draw.line((s(x), s(y1), s(end), s(y1)), fill=color, width=s(2))
    else:
        direction = 1 if y2 > y1 else -1
        for y in range(y1, y2, 16 * direction):
            end = y + 9 * direction
            draw.line((s(x1), s(y), s(x1), s(end)), fill=color, width=s(2))
    arrow(x2 - 5, y2, x2, y2, color, 2)


def layer(x: int, y: int, w: int, h: int, title: str, accent, fill=SURFACE):
    round_box(x, y, w, h, accent, fill, 12, 2)
    centered(x, y + 12, w, title, 20, WHITE, True)


def chip(x: int, y: int, w: int, h: int, label: str, accent, size=15, fill=SURFACE_3):
    round_box(x, y, w, h, accent, fill, 8, 1)
    centered(x, y + (h - size) // 2 - 3, w, label, size, WHITE, True)


def side_card(x: int, y: int, w: int, h: int, title: str, lines: list[str], accent):
    round_box(x, y, w, h, accent, SURFACE, 12, 2)
    text(x + 17, y + 15, title, 18, WHITE, True)
    for i, line in enumerate(lines):
        text(x + 17, y + 51 + i * 25, line, 14, SOFT)


# Background geometry and title
for x in range(30, WIDTH - 20, 40):
    draw.line((s(x), s(148), s(x), s(1190)), fill=(13, 27, 46), width=1)
for y in range(160, 1190, 40):
    draw.line((s(30), s(y), s(1470), s(y)), fill=(13, 27, 46), width=1)
text(36, 24, "NEUROROUTE", 17, CYAN, True)
text(36, 52, "System architecture", 38, WHITE, True)
text(38, 108, "A layered view of requests, routing, providers, evidence, and persistence", 18, SOFT)
draw.line((s(36), s(143), s(1464), s(143)), fill=(42, 100, 133), width=s(1))

# Three major boundaries, following the reference's left / center / right structure.
round_box(35, 168, 237, 1002, CYAN, (8, 22, 40), 14, 2)
round_box(295, 168, 862, 1002, TEAL, (9, 25, 42), 14, 2)
round_box(1180, 168, 285, 1002, CYAN, (8, 22, 40), 14, 2)
centered(35, 183, 237, "INPUTS & EVIDENCE", 19, WHITE, True)
centered(295, 183, 862, "FASTAPI BACKEND", 23, WHITE, True)
centered(1180, 183, 285, "REACT / TYPESCRIPT", 20, WHITE, True)
centered(1180, 209, 285, "FRONTEND", 18, SOFT, True)

# Data and user-facing surfaces.
side_card(51, 243, 204, 146, "User requests", ["Text prompts", "Image or audio input", "Mode and policy"], CYAN)
side_card(51, 412, 204, 156, "Knowledge files", ["TXT / PDF / DOCX", "Tenant-owned sources", "Indexed chunks"], TEAL)
side_card(51, 591, 204, 156, "External evidence", ["Web search", "Fetched URLs", "Tool results"], YELLOW)
side_card(51, 770, 204, 156, "Feedback", ["Run outcomes", "Quality labels", "Routing signals"], PURPLE)
round_box(51, 948, 204, 191, CYAN, SURFACE_2, 12, 1)
text(68, 969, "Trust boundary", 18, WHITE, True)
text(68, 1010, "Uploaded and web text", 14, SOFT)
text(68, 1035, "is treated as untrusted", 14, SOFT)
text(68, 1060, "data before generation.", 14, SOFT)

side_card(1197, 244, 251, 122, "Landing & auth", ["Landing experience", "Signup / login"], CYAN)
side_card(1197, 384, 251, 118, "Dashboard", ["Overview and navigation", "Protected account area"], CYAN)
side_card(1197, 520, 251, 163, "Request workspace", ["Playground", "Knowledge base", "Providers & models"], CYAN)
side_card(1197, 700, 251, 173, "Results & insight", ["Execution traces", "Analytics / comparisons", "PDF / Excel reports"], CYAN)
side_card(1197, 890, 251, 249, "System controls", ["Benchmarks", "Administration", "Versioned settings", "Admin key in memory"], CYAN)

# Backend layers.
layer(313, 242, 826, 150, "API GATEWAY", CYAN, SURFACE_2)
api_labels = [
    ("Auth & users", 330, 287),
    ("Inference & plan", 527, 287),
    ("Traces & feedback", 724, 287),
    ("Knowledge & jobs", 921, 287),
    ("Analytics", 330, 335),
    ("Reports", 527, 335),
    ("Benchmarks", 724, 335),
    ("Admin", 921, 335),
]
for label, x, y in api_labels:
    chip(x, y, 182, 37, label, CYAN, 14)

layer(313, 411, 826, 160, "ROUTING & EXECUTION CORE", TEAL)
for label, x in [
    ("Request analysis", 330),
    ("Mode & policy", 527),
    ("Model eligibility", 724),
    ("Graph planner", 921),
]:
    chip(x, 458, 182, 41, label, TEAL, 14)
for label, x in [
    ("Fast text path", 330),
    ("Adaptive executor", 527),
    ("Budget / retries", 724),
    ("Realtime direct", 921),
]:
    chip(x, 512, 182, 41, label, TEAL, 14)

layer(313, 590, 826, 185, "SERVICES & INTELLIGENCE", YELLOW)
for label, x in [
    ("Hybrid KB retrieval", 330),
    ("Media processing", 527),
    ("Tools / web", 724),
    ("Verification", 921),
]:
    chip(x, 640, 182, 44, label, YELLOW, 14)
for label, x in [
    ("Cache / memory", 330),
    ("Learned routing", 527),
    ("Benchmarks / judge", 724),
    ("Trace / metrics", 921),
]:
    chip(x, 701, 182, 44, label, YELLOW, 14)

layer(313, 794, 826, 137, "MODEL PROVIDER LAYER", PINK)
for label, x in [
    ("Groq · primary", 330),
    ("Gemini · primary", 527),
    ("Mistral · optional", 724),
    ("OpenRouter · fallback", 921),
]:
    chip(x, 846, 182, 51, label, PINK, 14)

layer(313, 949, 826, 190, "MONGODB ATLAS · SOURCE OF TRUTH", PURPLE, SURFACE_2)
for label, x in [
    ("Accounts / sessions", 330),
    ("Versioned settings", 527),
    ("Model catalog", 724),
    ("Traces / events", 921),
]:
    chip(x, 1002, 182, 43, label, PURPLE, 14)
for label, x in [
    ("KB docs / chunks", 330),
    ("Jobs / benchmarks", 527),
    ("Analytics", 724),
    ("Feedback / cache", 921),
]:
    chip(x, 1063, 182, 43, label, PURPLE, 14)

# Flow arrows occupy gaps between layer boundaries.
arrow(726, 393, 726, 409, CYAN)
arrow(726, 572, 726, 588, TEAL)
arrow(726, 776, 726, 792, YELLOW)
arrow(726, 932, 726, 947, PINK)

# External connections, drawn in the clear gutters.
arrow(274, 316, 311, 316, CYAN)
arrow(1178, 316, 1141, 316, CYAN)
arrow(274, 507, 311, 507, TEAL)
arrow(274, 669, 311, 669, YELLOW)
arrow(274, 848, 311, 848, PURPLE)
arrow(1140, 791, 1177, 791, CYAN)

# The lower strip distinguishes process workers, deployment and optional telemetry.
round_box(35, 1195, 454, 100, TEAL, SURFACE, 12, 2)
round_box(514, 1195, 454, 100, PURPLE, SURFACE, 12, 2)
round_box(993, 1195, 472, 100, CYAN, SURFACE, 12, 2)
centered(35, 1210, 454, "BACKGROUND WORKERS", 18, WHITE, True)
centered(35, 1246, 454, "Ingestion · discovery · shadow · calibration", 14, SOFT)
centered(514, 1210, 454, "SEPARATE DEPLOYMENT", 18, WHITE, True)
centered(514, 1246, 454, "Backend service  /  frontend static build", 14, SOFT)
centered(993, 1210, 472, "OPTIONAL OBSERVABILITY", 18, WHITE, True)
centered(993, 1246, 472, "Langfuse mirror · MongoDB traces remain primary", 14, SOFT)

OUTPUT.parent.mkdir(parents=True, exist_ok=True)
image.save(OUTPUT, format="PNG", optimize=True, dpi=(220, 220))
print(f"Wrote {OUTPUT} ({image.width} x {image.height})")
