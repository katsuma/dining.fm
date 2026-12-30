"""Render a placement to a small mp4 that approximates what Final Cut will show.

ffmpeg may lack `drawtext`, so text is drawn with Pillow. The timeline is cut wherever
anything appears or disappears, and each stretch is encoded on its own.
"""

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import progress

from .timeline import CAPTION_STYLE, CHAPTER_STYLE, VIDEO, probe, video_format

W, H, FPS = 1280, 720, 60
UNIT = FPS  # frames of a still picture that are encoded once and repeated
FONTS = {"W4": "/System/Library/Fonts/ヒラギノ丸ゴ ProN W4.ttc", "W8": "/System/Library/Fonts/ヒラギノ角ゴシック W8.ttc"}


def _run(*args, first=0):
    """ffmpeg, telling how far it is; `first` is the frame of the whole at which its output starts."""
    command = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-progress", "pipe:1", *map(str, args)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as encoder:
        try:
            for line in encoder.stdout:
                name, _, value = line.strip().partition("=")
                if name == "frame" and value.isdigit():
                    progress.at((first + int(value)) / FPS)
        except BaseException:
            encoder.kill()
            raise
    if encoder.returncode:
        raise subprocess.CalledProcessError(encoder.returncode, command)


def _place(canvas, picture, scale=1, position=(0, 0)):
    """Final Cut's 'fit', then scale and offset; offsets are in percent of the frame height."""
    fit = min(W / picture.width, H / picture.height) * scale
    small = picture.resize((round(picture.width * fit), round(picture.height * fit)), Image.LANCZOS)
    x = (W - small.width) / 2 + position[0] / 100 * H
    y = (H - small.height) / 2 - position[1] / 100 * H
    canvas.paste(small, (round(x), round(y)))


def _write(canvas, item, style):
    k = H / 1080
    x, y = item.get("at", style["at"])
    font = ImageFont.truetype(FONTS[style["face"]], round(item.get("size", style["size"]) * k))
    ImageDraw.Draw(canvas).text(
        (W / 2 + x * k, H / 2 - y * k), item["text"], font=font, fill="black",
        anchor="rs" if style["align"] == "right" else "ms", stroke_width=3, stroke_fill="white")


def render(placement, audio, background, media_dir, out, work, film=None):
    work.mkdir(parents=True, exist_ok=True)
    f = lambda s: round(s * FPS)
    total = f(placement["end"])
    media, chapters, captions = (placement[k] for k in ("media", "chapters", "captions"))
    edges = sorted({0, total} | {f(i[k]) for i in media + chapters + captions for k in ("start", "end")})
    base = Image.new("RGB", (W, H), "black")
    _place(base, Image.open(background).convert("RGB"))
    stills, parts = {}, []

    def still(name):
        if name not in stills:
            jpg = work / f"still{len(stills)}.jpg"
            subprocess.run(["sips", "-s", "format", "jpeg", "-Z", "2600", str(Path(media_dir) / name), "--out", str(jpg)],
                           check=True, capture_output=True)
            stills[name] = Image.open(jpg).convert("RGB")
        return stills[name]

    progress.expect(total / FPS, unit=progress.CLOCK)
    ground = work / "ground.png"
    base.save(ground)
    for n, (a, b) in enumerate(zip(edges, edges[1:])):
        on = lambda items: [i for i in items if f(i["start"]) <= a < f(i["end"])]
        shown = on(media)[-1:]
        moving = shown and Path(shown[0]["file"]).suffix.lower() in VIDEO
        layer = Image.new("RGBA", (W, H)) if moving or film else base.copy()
        if shown and not moving:
            _place(layer, still(shown[0]["file"]), shown[0].get("scale", 1), shown[0].get("position", (0, 0)))
        behind = film and not moving and layer.getchannel("A").getextrema()[0] < 255  # the film can be seen
        for items, style in ((chapters, CHAPTER_STYLE), (captions, CAPTION_STYLE)):
            for i in on(items):
                _write(layer, i, style)
        picture, part = work / "layer.png", work / f"part{n:04}.mp4"
        layer.save(picture)
        if moving:
            at = shown[0]["src"] + (a - f(shown[0]["start"])) / FPS
            path = Path(media_dir) / shown[0]["file"]
            w, h, _ = video_format(probe(path)[0]["video"])
            source, graph = ["-ss", at, "-i", path, "-i", picture], f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,fps={FPS},setsar=1"
            if w * H != h * W:  # the background shows beside it, and every part has the same size
                source += ["-ss", a / FPS, "-i", film] if film else ["-loop", 1, "-framerate", 1, "-i", ground]
                graph += f"[s];[2:v]scale={W}:{H}[g];[g][s]overlay=(W-w)/2:(H-h)/2:eof_action=repeat,fps={FPS}"
            source += ["-filter_complex", graph + "[v];[v][1:v]overlay,format=yuv420p"]
        elif behind:
            source = ["-ss", a / FPS, "-i", film, "-i", picture, "-filter_complex",
                      f"[0:v]scale={W}:{H},fps={FPS},setsar=1[v];[v][1:v]overlay,format=yuv420p"]
        else:
            source = ["-loop", 1, "-framerate", FPS, "-i", picture, "-vf", "format=yuv420p", "-tune", "stillimage"]

        def encode(frames, part):
            _run(*source, "-frames:v", frames, "-an", "-r", FPS, "-c:v", "libx264", "-preset", "veryfast",
                 "-threads", 4, "-crf", 20, "-video_track_timescale", 30000, part, first=a)
            return part
        times, rest = (0, b - a) if moving or behind else divmod(b - a, UNIT)
        if times:
            parts += [encode(UNIT, part)] * times
        if rest:
            parts.append(encode(rest, work / f"part{n:04}-rest.mp4"))
        progress.at(b / FPS)
    progress.expect(total / FPS, "音声と結合", progress.CLOCK)
    listing = work / "parts.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    _run("-f", "concat", "-safe", 0, "-i", listing, "-i", audio, "-map", "0:v", "-map", "1:a:0", "-t", total / FPS,
         "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out)
