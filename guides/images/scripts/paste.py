#!/usr/bin/env python3
"""paste.py ORIGINAL EDITED OUT.png [--box X,Y,W,H] [--polygon X,Y X,Y X,Y ...] [--feather 6] [--threshold 14]

Puts an edited image, or an edited crop, back into the original. Only what the edit really changed is
taken: pixels inside --polygon (default: the whole box) that differ by more than --threshold, with a soft
edge of --feather pixels. Everything else keeps the original's exact values. Coordinates are pixels of the
original. Prints and records how much of the image changed."""

import argparse

import numpy as np
from common import load_rgb, numbers, save, to_image
from PIL import Image, ImageDraw, ImageFilter


def blend_mask(original, edited, box, polygon, feather, threshold) -> np.ndarray:
    """0 to 1 per pixel: how much of the edit to take. Exactly 0 outside the box and the polygon."""
    height, width = original.shape[:2]
    x, y, w, h = box
    area = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(area)
    if polygon:
        draw.polygon([tuple(v) for v in polygon], fill=255)
    else:
        draw.rectangle((x, y, x + w - 1, y + h - 1), fill=255)
    inside = np.zeros((height, width), bool)
    inside[y:y + h, x:x + w] = True
    allowed = (np.asarray(area) > 0) & inside
    # What changed, without specks, grown a little so the feather falls outside the change.
    changed = Image.fromarray(((np.abs(edited - original).max(-1) > threshold) * 255).astype("uint8"))
    changed = changed.filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.MaxFilter(2 * feather + 3))
    soft = changed.filter(ImageFilter.GaussianBlur(feather / 2)) if feather else changed
    edge = Image.fromarray((allowed * 255).astype("uint8"))
    if feather:  # fade toward the limit from the inside, so nothing leaks past it
        edge = edge.filter(ImageFilter.MinFilter(2 * (feather // 2) + 1)).filter(ImageFilter.GaussianBlur(feather / 2))
    mask = np.asarray(soft).astype(float) / 255 * (np.asarray(edge).astype(float) / 255)
    mask[~allowed] = 0
    return mask


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("original")
    p.add_argument("edited")
    p.add_argument("out")
    p.add_argument("--box", type=numbers(4), metavar="X,Y,W,H", help="where the crop came from; default: all")
    p.add_argument("--polygon", type=numbers(2, float), nargs="+", metavar="X,Y")
    p.add_argument("--feather", type=int, default=6)
    p.add_argument("--threshold", type=float, default=14)
    a = p.parse_args()
    original = load_rgb(a.original)
    height, width = original.shape[:2]
    x, y, w, h = box = a.box or (0, 0, width, height)
    if w < 1 or h < 1 or x < 0 or y < 0 or x + w > width or y + h > height:
        p.error(f"--box does not fit in the {width}x{height} original")
    if a.polygon and len(a.polygon) < 3:
        p.error("--polygon needs at least three points")
    if a.feather < 0:
        p.error("--feather is 0 or more")
    crop = to_image(load_rgb(a.edited))
    if crop.width * h != crop.height * w:
        p.error(f"the edited image ({crop.width}x{crop.height}) has another shape than the box ({w}x{h})")
    edited = original.copy()
    edited[y:y + h, x:x + w] = np.asarray(crop.resize((w, h), Image.LANCZOS)).astype(float)
    mask = blend_mask(original, edited, box, a.polygon, a.feather, a.threshold)[..., None]
    result = (original * (1 - mask) + edited * mask).clip(0, 255).round()
    changed = (result != original).any(-1)
    rows, cols = np.nonzero(changed)
    bounds = [int(cols.min()), int(rows.min()), int(np.ptp(cols)) + 1, int(np.ptp(rows)) + 1] if len(rows) else None
    save(to_image(result), a.out, "paste", [a.original, a.edited], box=list(box),
         polygon=[list(v) for v in a.polygon] if a.polygon else None,
         changed_percent=round(100 * float(changed.mean()), 2), changed_bounds=bounds)


if __name__ == "__main__":
    main()
