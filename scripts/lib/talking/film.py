"""The background illustration as a silent video: the mouth of whoever speaks moves, and the confetti floats."""

import hashlib
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import progress
from autocut import truth

from . import drift, lips, mouths, voice

SIZE = (1920, 1080)
DRAWN, FPS = 30, 60  # how often anything may change, and the frame rate of the sequence in Final Cut
LEAST = 0.01         # share of the episode that each of the two speaks alone at least
ALONE = 0.4          # share of all speech that is of one person alone at least: about 0.7 is usual, and below 0.15
                     # both microphones hear both people alike
MATCHED = 0.7        # share of the episode that is found in the raw tracks at least
VERSION = 3          # raise when the result changes, or videos made before are used again


class Unsure(Exception):
    """It cannot be told who speaks."""


def judge(track_paths, found):
    """Levels of both microphones over the whole episode; raises Unsure if they do not tell the two apart."""
    if sum(b - a for a, b in found["unmatched"]) > (1 - MATCHED) * found["length"]:
        raise Unsure("録音と照らし合わせられない区間が多すぎます")
    levels = voice.aired(voice.levels(track_paths), found["pieces"], found["starts"], 0, found["length"])
    first, second = (voice.speaking(levels[k], levels[1 - k]) for k in (0, 1))
    alone = [(first & ~second).mean(), (second & ~first).mean()]
    if min(alone) < LEAST or sum(alone) < ALONE * (first | second).mean():
        raise Unsure("2人の声を聞き分けられません")
    return levels


def write(pictures, shown, out, floating=None):
    """A video of `pictures[key]` for each key in `shown`, DRAWN of them a second."""
    height, width = next(iter(pictures.values())).shape[:2]
    raw = {key: np.concatenate([np.round(p).astype(np.uint8).ravel() for p in drift.planes(picture)])
           for key, picture in pictures.items()}
    # Most of the picture stands still, so at a lower quality every keyframe would show as a flicker.
    encoder = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{width}x{height}",
         "-r", str(DRAWN), "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709",
         "-color_trc", "bt709", "-i", "pipe:0", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "4",
         "-threads", "6", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    try:
        for n, key in enumerate(shown):
            encoder.stdin.write(floating.add(raw[key], n / DRAWN) if floating else raw[key])
            progress.at((n + 1) / DRAWN)
        encoder.stdin.close()
    except BrokenPipeError:
        pass  # its exit code tells
    if encoder.wait():
        raise subprocess.CalledProcessError(encoder.returncode, "ffmpeg")


def make(picture, mp3, track_paths, alignment, end, folder, name):
    """(path of the video for the first `end` seconds of the episode, whether the confetti floats in it). It is in
    `folder`; one made before from the same sources is used again. Raises mouths.Unknown or Unsure if there cannot
    be one."""
    art = mouths.load(picture)
    entry = mouths.find(art)
    try:
        rest, things = drift.lift(art, entry.get("floating", []))
        floating = things and drift.Floating(things, art.shape[1::-1], SIZE)
    except drift.Attached:
        rest, floating = art, None
    drifts = [[t[k] for k in ("reach", "middle", "period", "phase")] for t in (things if floating else [])]
    sources = [(Path(p).name, Path(p).stat().st_size, Path(p).stat().st_mtime_ns) for p in (mp3, *track_paths)]
    key = hashlib.sha256(repr((VERSION, mouths.fingerprint(art), entry, drifts, sources, round(end, 3))).encode()).hexdigest()
    out = Path(folder) / f"{name} {key[:8]}.mp4"
    if out.exists():
        progress.cached()
        return out, bool(floating)
    progress.working()  # even if the alignment is cached
    levels = judge(track_paths, truth.recover(mp3, track_paths, alignment))
    progress.expect(None, "動きの計算")
    frames = int(np.ceil(end * DRAWN))
    said = [lips.shapes(levels[k], levels[1 - k], DRAWN, frames).tolist() for k in (0, 1)]
    pictures = {pair: np.array(Image.fromarray(drawn).resize(SIZE, Image.LANCZOS))
                for pair, drawn in mouths.drawings(rest, entry).items()}
    with tempfile.TemporaryDirectory(dir=folder, prefix=".talking-") as work:
        made = Path(work) / "film.mp4"
        progress.expect(frames / DRAWN, "書き出し", progress.CLOCK)
        write(pictures, zip(*said), made, floating)
        made.rename(out)
    return out, bool(floating)
