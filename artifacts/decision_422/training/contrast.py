"""Check actual solid interiors and composited backgrounds on the captured A mobile screens."""

import json
from collections import Counter
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent


def luminance(color):
    channels = (c / 255 for c in color)
    rgb = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels)
    return sum(k * value for k, value in zip((0.2126, 0.7152, 0.0722), rgb, strict=True))


def contrast(a, b):
    lo, hi = sorted((luminance(a), luminance(b)))
    return (hi + 0.05) / (lo + 0.05)


def pixels(image, box):
    crop = image.crop(box)
    return Counter(
        crop.get_flattened_data() if hasattr(crop, "get_flattened_data") else crop.getdata()
    )


def measure(mode):
    image = Image.open(ROOT / f"A/after/{mode}-390.png").convert("RGB")
    assert image.size == (390, 844)
    fields = {}

    def sample(box, i):
        return pixels(image, box).most_common()[i][0]

    panel = sample((26, 310, 234, 356), 0)
    title = sample((26, 310, 234, 356), 2)
    label = sample((27, 370, 300, 390), 1)
    button = sample((48, 628, 332, 655), 0)
    caption = sample((48, 628, 332, 655), 1)
    line = sample((38, 462, 104, 475), 0)
    border = sample((38, 462, 104, 475), 1)
    focus = sample((102, 454, 131, 482), 1)
    strip = (45, 165, 210, 192)
    measured = pixels(image, strip)
    assert measured[label] > 30
    # Flat parts of the live blurred toolbar. Adjacent antialiased glyph
    # edges are blends, not background swatches.
    glass = min(
        (color for color, n in measured.items() if n >= 100), key=lambda c: contrast(c, label)
    )
    assert (
        focus
        in pixels(Image.open(ROOT / "A/after/review-later.png").convert("RGB"), (21, 84, 366, 99))
        or mode == "dark"
    )
    for label, a, b, minimum in [
        ("card", title, panel, 4.5),
        ("muted", label, panel, 4.5),
        ("glass", label, glass, 4.5),
        ("record", caption, button, 4.5),
        ("dot", focus, panel, 3),
        ("track", button, line, 3),
        ("track_boundary", border, line, 3),
    ]:
        ratio = contrast(a, b)
        fields[label] = dict(foreground=a, background=b, ratio=round(ratio, 3), minimum=minimum)
        assert ratio >= minimum, (mode, label, ratio)
    return fields


if __name__ == "__main__":
    result = {mode: measure(mode) for mode in ("review", "dark")}
    print(json.dumps(result, indent=2))
