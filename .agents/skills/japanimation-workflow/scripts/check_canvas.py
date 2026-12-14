"""Check a full-frame 16:9 source canvas before camera moves."""
import argparse
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path

from PIL import Image


def required_canvas(delivery, zoom):
    factor = max(Decimal(2), zoom)
    return tuple(int((n * factor).to_integral_value(rounding=ROUND_CEILING))
                 for n in delivery)


def parse_zoom(value):
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("zoom must be a number") from exc


def main():
    sizes = {"1080p": (1920, 1080), "4k": (3840, 2160)}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--delivery", choices=sizes, required=True, type=str.lower)
    parser.add_argument("--zoom", type=parse_zoom, default=Decimal(1),
                        help="Tightest zoom relative to the full frame (minimum 1)")
    args = parser.parse_args()
    if not args.zoom.is_finite() or args.zoom < 1:
        parser.error("zoom must be finite and at least 1")
    with Image.open(args.image) as image:
        w, h = image.size
        if image.getexif().get(274) in (5, 6, 7, 8):
            w, h = h, w
        image.load()
    rw, rh = required_canvas(sizes[args.delivery], args.zoom)
    fits = w >= rw and h >= rh
    print(f"{'PASS' if fits else 'FAIL'}  {w}×{h}  minimum {rw}×{rh}"
          f"  delivery {args.delivery}  zoom {args.zoom}×")
    print("Dimensions only. Check original detail, crop path and overscan separately.")
    return 0 if fits else 1


if __name__ == "__main__":
    raise SystemExit(main())
