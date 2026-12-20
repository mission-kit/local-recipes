"""Shared by the finishing scripts: reading, writing without overwriting, and argument types."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


def load_rgb(path: str) -> np.ndarray:
    """RGB as floats, 0 to 255. Transparent pixels are laid on white."""
    with Image.open(path) as im:
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, (255, 255, 255, 255)), im)
        return np.asarray(im.convert("RGB")).astype(float)


def to_image(a: np.ndarray) -> Image.Image:
    return Image.fromarray(a.clip(0, 255).round().astype("uint8"))


def numbers(count: int, kind=int):
    """Argument type for COUNT comma-separated numbers."""
    def parse(text: str):
        try:
            values = tuple(kind(x) for x in text.split(","))
        except ValueError:
            values = ()
        if len(values) != count:
            raise argparse.ArgumentTypeError(f"expected {count} comma-separated numbers, got {text!r}")
        return values
    return parse


def save(image: Image.Image, out: str, operation: str, sources: list[str], **facts) -> dict:
    """Write OUT and, next to it, OUT's .json with the operation and the sha256 of each file."""
    path = Path(out)
    if path.suffix != ".png":
        sys.exit("the output ends in .png")
    note = path.with_suffix(".json")
    for p in (path, note):
        if p.exists():
            sys.exit(f"{p} already exists; it is not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:
        image.save(f, format="PNG")

    def entry(p) -> dict:
        return {"file": Path(p).name, "sha256": hashlib.sha256(Path(p).read_bytes()).hexdigest()}

    info = {**entry(path), "operation": operation, "sources": [entry(s) for s in sources], **facts}
    with open(note, "x") as f:
        f.write(json.dumps(info, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({"file": out, **facts}, ensure_ascii=False))
    return info
