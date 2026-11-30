"""Visual regression helper for the GTK GUI.

Usage:
  python tests/visual_audit.py --baseline    # capture baseline screenshots
  python tests/visual_audit.py --check       # compare against baseline

Requires ImageMagick `import` and PIL.
"""

import argparse
import subprocess
from pathlib import Path

from PIL import Image, ImageChops

BASE = Path(__file__).parent / "visual_baseline"
WINDOWS = ["Server Monitor"]


def capture(name, out):
    subprocess.run(["import", "-window", name, str(out)], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    BASE.mkdir(parents=True, exist_ok=True)

    for name in WINDOWS:
        path = BASE / f"{name.replace(' ', '_')}.png"
        if args.baseline:
            capture(name, path)
            print("saved", path)
        elif args.check:
            tmp = BASE / f"{name.replace(' ', '_')}_new.png"
            capture(name, tmp)
            a, b = Image.open(path), Image.open(tmp)
            if a.size != b.size:
                print(f"FAIL size: {a.size} != {b.size}")
                continue
            diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
            bbox = diff.getbbox()
            if bbox:
                print(f"FAIL visual diff in {bbox}")
            else:
                print("OK", name)
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
