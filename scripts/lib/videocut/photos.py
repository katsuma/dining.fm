"""Photos as they are seen: upright, and in a format that Final Cut Pro can be expected to read.

Phones store a photo as the sensor saw it, with a note on how to turn it. `sips` leaves the
note alone, whatever it converts, so Pillow can read it from the result and follow it.
"""

import hashlib
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

from .names import fitted

PICTURE = {".heic", ".png", ".jpg", ".jpeg", ".webp", ".avif"}
ORIENTATION, SIDEWAYS = 0x0112, {5, 6, 7, 8}  # EXIF


def _sips(path, *options, form="jpeg"):
    """What sips makes of a photo, loaded but not turned yet."""
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "a"
        done = subprocess.run(["sips", "-s", "format", form, *options, str(path), "--out", str(out)],
                              capture_output=True, text=True)
        if done.returncode or not out.exists():  # it may fail without saying so in its exit status
            raise OSError(f"{Path(path).name} cannot be read")
        image = Image.open(out)
        image.load()
        return image


@lru_cache(maxsize=None)
def orientation(path):
    """How the stored picture has to be turned, as in EXIF; 1 if it is upright."""
    return _sips(path, "-Z", "16").getexif().get(ORIENTATION, 1)


def size(path):
    """(width, height) as it is seen."""
    out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
                         check=True, capture_output=True, text=True).stdout.split()
    w, h = (int(out[out.index(key) + 1]) for key in ("pixelWidth:", "pixelHeight:"))
    return (h, w) if orientation(path) in SIDEWAYS else (w, h)


def shrunk(path, longest):
    """An upright copy whose longer side has this many pixels."""
    return ImageOps.exif_transpose(_sips(path, "-Z", str(longest))).convert("RGB")


def foreign(path):
    """Whether it is WebP or AVIF, whatever it is called: browsers also save them as .jpg."""
    with open(path, "rb") as file:
        head = file.read(64)
    return head[:4] == b"RIFF" and head[8:12] == b"WEBP" or head[4:8] == b"ftyp" and (b"avif" in head or b"avis" in head)


def copy(path, folder):
    """An upright PNG of a photo, on white where it is transparent. It is only made again when the photo changes."""
    stat = path.stat()
    key = hashlib.sha256(f"{path.name}\n{stat.st_size}\n{stat.st_mtime_ns}".encode()).hexdigest()[:8]
    out = folder / fitted(path.stem, f" {key}.png")
    if not out.exists():
        image = ImageOps.exif_transpose(_sips(path, form="png"))
        profile = image.info.get("icc_profile") if image.mode.startswith("RGB") else None  # not one for gray
        if image.has_transparency_data:
            image = image.convert("RGBA")
            image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
        folder.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".part")
        image.convert("RGB").save(part, "PNG", icc_profile=profile)
        part.replace(out)
    return out
