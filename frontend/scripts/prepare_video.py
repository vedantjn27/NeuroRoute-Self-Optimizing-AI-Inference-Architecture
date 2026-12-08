"""Create a silent, browser-ready background loop and its poster with FFmpeg.

Pass --ffmpeg /path/to/ffmpeg if it is not on PATH.
"""

import argparse
import subprocess
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "media/neural-signal-flow.mp4"
OUTPUT = ROOT / "public/media/neural-signal-flow-muted.mp4"
POSTER = ROOT / "public/media/neural-signal-flow-poster.webp"
FILTER = (
    "[0:v]trim=start=0.8:end=9.2,setpts=PTS-STARTPTS,fps=24[mid];"
    "[0:v]trim=start=9.2:end=10,setpts=PTS-STARTPTS,fps=24[tail];"
    "[0:v]trim=start=0:end=0.8,setpts=PTS-STARTPTS,fps=24[head];"
    "[tail][head]xfade=transition=fade:duration=0.8:offset=0[bridge];"
    "[mid][bridge]concat=n=2:v=1:a=0[out]"
)

parser = argparse.ArgumentParser()
parser.add_argument("--ffmpeg", default="ffmpeg")
ffmpeg = parser.parse_args().ffmpeg
OUTPUT.parent.mkdir(parents=True, exist_ok=True)
subprocess.run(
    [
        ffmpeg, "-loglevel", "error", "-y", "-i", str(SOURCE),
        "-filter_complex", FILTER, "-map", "[out]", "-an", "-c:v",
        "libx264", "-preset", "medium", "-crf", "25", "-pix_fmt",
        "yuv420p", "-movflags", "+faststart", str(OUTPUT),
    ],
    check=True,
)
temporary_poster = OUTPUT.parent / "neural-signal-flow-poster.png"
try:
    subprocess.run(
        [ffmpeg, "-loglevel", "error", "-y", "-ss", "1.5", "-i", str(OUTPUT),
         "-frames:v", "1", str(temporary_poster)],
        check=True,
    )
    with Image.open(temporary_poster) as image:
        image.save(POSTER, "WEBP", quality=84, method=6)
finally:
    temporary_poster.unlink(missing_ok=True)
print(OUTPUT, OUTPUT.stat().st_size, "bytes")
print(POSTER, POSTER.stat().st_size, "bytes")
