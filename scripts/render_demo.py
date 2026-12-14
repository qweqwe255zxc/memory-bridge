"""Render an English demo GIF from a verified scripts/demo.py transcript.

Run with Pillow in a separate environment. See docs/VERIFICATION.md.
"""

import argparse
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def render(transcript: str, font: Path, destination: Path) -> None:
    lines = [line for line in transcript.splitlines() if line.strip()]
    if (
        len(lines) != 9
        or lines[0].split() != ["1", "memory_save_project", "/", "Demo"]
        or not re.fullmatch(
            r"saved +02_Projects/demo-[a-f0-9]{12}/Sessions/[a-f0-9]{64}\.md", lines[1]
        )
        or lines[2:5] != ["Markdown", "- Use SQLite", "- Add CSV export"]
        or lines[5].split() != ["2", "memory_project_context", "/", "Demo"]
        or lines[6:8] != lines[3:5]
        or lines[8] != "PASS   2 MCP processes   /   1 note   /   no changes on read"
    ):
        raise ValueError("Expected a complete, successful synthetic Demo run")

    ink, muted, green, blue = "#eef4f9", "#a6b6c8", "#72e0ba", "#92c6ff"
    frames = []
    times = [1200, 900, 1100, 1700, 1200, 1600, 4100]
    for phase in range(len(times)):
        image = Image.new("RGB", (1320, 692), "#0e151e")
        draw = ImageDraw.Draw(image)

        def label(x, y, text, size=28, color=ink, draw=draw):
            face = ImageFont.truetype(str(font), size)
            if x + draw.textlength(text, font=face) > 1280:
                raise ValueError("Font is too wide for this transcript")
            draw.text((x, y), text, font=face, fill=color, anchor="lm")

        draw.rectangle((0, 0, 1319, 76), fill="#182431")
        label(48, 39, "Memory Bridge", 27)
        label(1028, 39, "MCP / stdio", 23, muted)
        label(48, 127, "$", 30, green)
        label(85, 127, "uv run --locked python scripts/demo.py", 30)
        draw.line((48, 174, 1272, 174), fill="#314050", width=2)
        if phase >= 1:
            label(48, 220, lines[0], 28, blue)
        if phase >= 2:
            folder, name = lines[1].split("/Sessions/")
            label(110, 271, folder + "/Sessions/" + name[:10] + "…" + name[-7:], 23, green)
        if phase >= 3:
            label(110, 319, lines[3])
            label(110, 362, lines[4])
        if phase >= 4:
            label(48, 435, lines[5], 28, blue)
        if phase >= 5:
            label(110, 486, lines[6])
            label(110, 529, lines[7])
        if phase >= 6:
            draw.rounded_rectangle((47, 585, 1273, 654), radius=10, fill="#14352f")
            label(74, 619, lines[8], 27, green)
        else:
            y = [216, 271, 319, 435, 486, 619][phase]
            x = [48, 110, 110, 48, 110, 48][phase]
            draw.rectangle((x, y - 12, x + 13, y + 13), fill=green)
        frames.append(image.quantize(colors=128, dither=Image.Dither.NONE))
    frames[0].save(destination, save_all=True, append_images=frames[1:], loop=0, duration=times)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--font", type=Path, required=True, help="Monospaced TrueType font")
    parser.add_argument("--output", type=Path, default=Path("docs/demo.gif"))
    args = parser.parse_args()
    render(args.transcript.read_text(encoding="utf-8"), args.font, args.output)
