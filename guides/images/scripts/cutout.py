#!/usr/bin/env python3
"""cutout.py IMAGE OUT.png [--background R,G,B] [--low 10] [--high 60] [--holes N]

Turns a flat background into transparency. The model cannot write a transparent background, so ask it for
a plain flat one and cut it here. Only background connected to the border is removed, so the same colour
inside the object stays; --holes N also opens enclosed areas of N pixels or more. Between --low and --high
(distance from the background colour) a pixel next to the background becomes partly transparent, and the
background's colour is taken out of it."""

import argparse
import sys

import numpy as np
from common import load_rgb, numbers, save
from PIL import Image


def spread(seed: np.ndarray, allowed: np.ndarray, steps: int | None = None) -> np.ndarray:
    """Grow SEED through ALLOWED, 4-connected; until nothing changes, or STEPS pixels far."""
    grown = seed & allowed
    while steps is None or steps > 0:
        new = grown.copy()
        if steps is None:  # whole runs along rows and columns at once, so few passes are enough
            for axis in (0, 1):
                for flip in (False, True):
                    g = np.flip(new, axis) if flip else new
                    ok = np.flip(allowed, axis) if flip else allowed
                    index = np.arange(g.shape[axis]).reshape((-1, 1) if axis == 0 else (1, -1))
                    last_seed = np.maximum.accumulate(np.where(g, index, -1), axis)
                    last_wall = np.maximum.accumulate(np.where(ok, -1, index), axis)
                    g = ok & (last_seed > last_wall)
                    new = np.flip(g, axis) if flip else g
        else:
            new[1:] |= grown[:-1]
            new[:-1] |= grown[1:]
            new[:, 1:] |= grown[:, :-1]
            new[:, :-1] |= grown[:, 1:]
            new &= allowed
            steps -= 1
        if (new == grown).all():
            break
        grown = new
    return grown


def background_mask(flat: np.ndarray, holes: int) -> np.ndarray:
    border = np.zeros_like(flat)
    border[0] = border[-1] = border[:, 0] = border[:, -1] = True
    found = spread(border, flat)
    left = flat & ~found
    while holes and left.any():
        seed = np.zeros_like(flat)
        seed[np.unravel_index(left.argmax(), left.shape)] = True
        region = spread(seed, left)
        if region.sum() >= holes:
            found |= region
        left &= ~region
    return found


def cut(a: np.ndarray, background, low: float, high: float, holes: int, reach: int = 24):
    distance = np.linalg.norm(a - background, axis=-1)
    gone = background_mask(distance < low, holes)
    near = spread(gone, gone | (distance < high), reach)  # the soft edge, followed from the background
    alpha = np.ones(distance.shape)
    alpha[near] = np.clip((distance[near] - low) / (high - low), 0, 1)
    alpha[gone] = 0
    k = alpha[..., None]
    colour = np.where(k > 0.02, (a - (1 - k) * background) / np.maximum(k, 0.02), 0)
    return np.dstack([colour.clip(0, 255), alpha * 255]).round().astype("uint8"), alpha


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("image")
    p.add_argument("out")
    p.add_argument("--background", type=numbers(3, float), metavar="R,G,B", help="default: median of the border")
    p.add_argument("--low", type=float, default=10)
    p.add_argument("--high", type=float, default=60)
    p.add_argument("--holes", type=int, default=0, metavar="N")
    a = p.parse_args()
    if not 0 < a.low < a.high:
        p.error("--low is above 0 and below --high")
    pixels = load_rgb(a.image)
    border = np.concatenate([pixels[:6].reshape(-1, 3), pixels[-6:].reshape(-1, 3),
                             pixels[:, :6].reshape(-1, 3), pixels[:, -6:].reshape(-1, 3)])
    background = np.array(a.background) if a.background else np.median(border, 0)
    flat_border = float((np.linalg.norm(border - background, axis=-1) < a.low).mean())
    rgba, alpha = cut(pixels, background, a.low, a.high, a.holes)
    save(Image.fromarray(rgba, "RGBA"), a.out, "cutout", [a.image], background=[round(float(v)) for v in background],
         flat_border_percent=round(100 * flat_border, 1), transparent_percent=round(100 * float((alpha == 0).mean()), 1),
         partial_percent=round(100 * float(((alpha > 0) & (alpha < 1)).mean()), 1))
    if flat_border < 0.95:
        print("warning: the border is not flat; look at the result before using it", file=sys.stderr)


if __name__ == "__main__":
    main()
