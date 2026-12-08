"""Prepare responsive WebP artwork from the original media files.

Run with a Python environment that has Pillow installed.
"""

from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "media"
OUTPUT = ROOT / "public/media"
OUTPUT.mkdir(parents=True, exist_ok=True)

for source in sorted(SOURCE.glob("*.png")):
    with Image.open(source) as image:
        image = image.convert("RGB")
        image.save(OUTPUT / f"{source.stem}.webp", "WEBP", quality=84, method=6)
        print(source.name, image.size, "->", f"{source.stem}.webp")

preview = ROOT.parent / "tmp/media-review/neural-core-preview.png"
with Image.open(preview) as image:
    image.thumbnail((900, 900), Image.Resampling.LANCZOS)
    image.save(OUTPUT / "neural-core-poster.webp", "WEBP", quality=88, method=6)
    image.thumbnail((500, 500), Image.Resampling.LANCZOS)
    image.save(OUTPUT / "neural-core-poster-mobile.webp", "WEBP", quality=82, method=6)
