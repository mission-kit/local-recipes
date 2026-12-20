#!/usr/bin/env python3
"""crop.py ORIGINAL OUT.png --box X,Y,W,H [--size WxH]

Cuts the part of an image to edit. The model works best near 1024x1024, so --size can enlarge a small
box. Put the edited crop back with paste.py and the same --box."""

import argparse

from common import load_rgb, numbers, save, to_image
from PIL import Image


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("original")
    p.add_argument("out")
    p.add_argument("--box", type=numbers(4), required=True, metavar="X,Y,W,H")
    p.add_argument("--size", help="WIDTHxHEIGHT of the crop written; default: the size of the box")
    a = p.parse_args()
    im = to_image(load_rgb(a.original))
    x, y, w, h = a.box
    if w < 1 or h < 1 or x < 0 or y < 0 or x + w > im.width or y + h > im.height:
        p.error(f"--box does not fit in the {im.width}x{im.height} image")
    part = im.crop((x, y, x + w, y + h))
    if a.size:
        try:
            width, height = (int(v) for v in a.size.split("x"))
        except ValueError:
            p.error("--size is WIDTHxHEIGHT")
        if width * h != height * w:
            p.error("--size has another shape than --box; the edit would come back stretched")
        part = part.resize((width, height), Image.LANCZOS)
    save(part, a.out, "crop", [a.original], box=list(a.box))


if __name__ == "__main__":
    main()
