#!/usr/bin/env python3
"""sheet.py OUT.png IMAGE ... [--sizes 512,160,64] [--backgrounds ffffff,202428]

One sheet for the person who approves: a column per image, in the order given (before, after), and below
each one the same image at the sizes it will really be used, on each background colour. An image that looks
right at 1024 can be unreadable at 64."""

import argparse
import re
from pathlib import Path

from common import save
from PIL import Image, ImageDraw


def colours(text: str) -> list[str]:
    values = text.split(",")
    if not all(re.fullmatch(r"[0-9a-fA-F]{6}", v) for v in values):
        raise argparse.ArgumentTypeError("expected colours as RRGGBB,RRGGBB")
    return [f"#{v}" for v in values]


def sizes(text: str) -> list[int]:
    if not re.fullmatch(r"[1-9]\d{0,3}(,[1-9]\d{0,3})*", text):
        raise argparse.ArgumentTypeError("expected widths in pixels, like 512,160,64")
    return [int(v) for v in text.split(",")]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out")
    p.add_argument("images", nargs="+")
    p.add_argument("--sizes", type=sizes, default=sizes("512,160,64"))
    p.add_argument("--backgrounds", type=colours, default=colours("ffffff,202428"))
    a = p.parse_args()
    gap, label, column = 16, 20, max(a.sizes)
    pictures = []
    for path in a.images:
        with Image.open(path) as im:
            pictures.append(im.convert("RGBA"))

    def scaled(im: Image.Image, width: int) -> Image.Image:
        return im.resize((width, max(1, round(im.height * width / im.width))), Image.LANCZOS)

    rows = [max(scaled(im, s).height for im in pictures) for s in a.sizes]
    block = sum(rows) + gap * (len(rows) + 1)
    sheet = Image.new("RGB", (gap + (column + gap) * len(pictures), label + block * len(a.backgrounds)), "#808080")
    draw = ImageDraw.Draw(sheet)
    for i, path in enumerate(a.images):
        draw.text((gap + i * (column + gap), 4), Path(path).name, fill="#ffffff")
    for b, colour in enumerate(a.backgrounds):
        top = label + b * block
        draw.rectangle((0, top, sheet.width, top + block), fill=colour)
        y = top + gap
        for size, row in zip(a.sizes, rows):
            for i, im in enumerate(pictures):
                small = scaled(im, size)
                sheet.paste(small, (gap + i * (column + gap), y), small)
            y += row + gap
    save(sheet, a.out, "sheet", a.images, sizes=a.sizes)


if __name__ == "__main__":
    main()
