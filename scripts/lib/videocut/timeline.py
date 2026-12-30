"""Turn a placement into an FCPXML 1.15 timeline for Final Cut Pro.

The finished audio is the only clip in the primary storyline; everything else is
connected to it on its own lane, so each item can be moved or deleted alone.
"""

import json
import subprocess
from fractions import Fraction
from math import floor
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from . import photos

FPS = 60
BACKGROUND, MEDIA, CHAPTER, CAPTION = 1, 2, 3, 4  # lanes
STILL_START = "3600s"  # where Final Cut itself starts stills, leaving room on both sides
CHAPTER_STYLE = {"font": "Hiragino Maru Gothic ProN", "face": "W4", "size": 48, "align": "right", "at": (920, 450)}
CAPTION_STYLE = {"font": "Hiragino Sans", "face": "W8", "size": 98, "align": "center", "at": (4.854, -423.299)}
OUTLINE = 'strokeColor="1 1 1 1" strokeWidth="-4"'  # negative: outline and fill
VIDEO = {".mp4", ".mov"}
RATES = {"23.98": Fraction(24000, 1001), "24": Fraction(24), "25": Fraction(25), "29.97": Fraction(30000, 1001),
         "30": Fraction(30), "50": Fraction(50), "59.94": Fraction(60000, 1001), "60": Fraction(60)}


def frame(seconds):
    return round(seconds * FPS)


def _time(value):
    value = Fraction(value)
    return f"{value.numerator}s" if value.denominator == 1 else f"{value.numerator}/{value.denominator}s"


def at(seconds):
    """A time on the sequence's frame grid."""
    return f"{frame(seconds) * 100}/6000s"


def probe(path):
    out = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:"
         "stream=codec_type,width,height,r_frame_rate,nb_frames,duration,sample_rate,channels:stream_tags=timecode"
         ":stream_side_data=rotation",
         "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout)
    kinds = {}
    for s in out["streams"]:
        kinds.setdefault(s["codec_type"], s)
    return kinds, float(out["format"].get("duration", 0))


def timecode_frames(code, rate):
    """Frame number of a timecode; `;` before the frames marks drop-frame."""
    h, m, s, f = (int(x) for x in code.replace(";", ":").split(":"))
    nominal = round(rate)
    minutes = h * 60 + m
    n = (minutes * 60 + s) * nominal + f
    return n - nominal // 15 * (minutes - minutes // 10) if ";" in code else n


def video_format(stream):
    """(width, height, name of the frame rate) as it is seen, or None if the rate is unusual."""
    w, h = stream["width"], stream["height"]
    if any(abs(int(d.get("rotation", 0))) % 180 == 90 for d in stream.get("side_data_list", ())):
        w, h = h, w
    rate = Fraction(stream["r_frame_rate"])
    name = min(RATES, key=lambda k: abs(RATES[k] - rate))
    return (w, h, name) if abs(RATES[name] - rate) < 0.01 else None


def frame_count(stream, length):
    """Frames of a video; some files only tell the length of the whole file."""
    if stream.get("nb_frames"):
        return int(stream["nb_frames"])
    seconds = float(stream.get("duration") or length)
    return round(seconds * RATES[video_format(stream)[2]])


def video_length(path):
    """Seconds of picture in a video, which may be a little less than the file's length."""
    kinds, length = probe(path)
    stream = kinds["video"]
    return float(frame_count(stream, length) / RATES[video_format(stream)[2]])


def unusable(path):
    """Why a file cannot go on the timeline, or None."""
    if path.suffix.lower() in photos.PICTURE:
        try:
            return None if all(photos.size(path)) else "壊れているか、読めない写真です"
        except (subprocess.CalledProcessError, OSError, ValueError):
            return "壊れているか、読めない写真です"
    if path.suffix.lower() not in VIDEO:
        return "対応していない形式です(使えるのは HEIC、JPEG、PNG、WebP、AVIF、MP4、MOV)"
    try:
        kinds, length = probe(path)
        if "video" not in kinds or not length:
            return "映像が入っていません"
        if not video_format(kinds["video"]):
            return f'対応していないコマ数です({kinds["video"]["r_frame_rate"]})'
    except (subprocess.CalledProcessError, ValueError, KeyError, ZeroDivisionError):
        return "壊れているか、読めない動画です"


def _title(item, style, lane, n):
    size = item.get("size", style["size"])
    x, y = item.get("at", style["at"])
    code, label = {"right": (2, "右揃え"), "center": (1, "水平方向に中央揃え")}[style["align"]]
    key = "9999/10199/10201"
    return (
        f'<title ref="custom" lane="{lane}" offset="{at(item["start"])}" name={quoteattr(item["text"])} '
        f'start="{STILL_START}" duration="{at_span(item)}">'
        f'<param name="位置" key="{key}/1/100/101" value="{x} {y}"/>'
        f'<param name="配置" key="{key}/2/354/1002961760/401" value="{code} ({label})"/>'
        f'<param name="Out Sequencing" key="{key}/4/10233/201/202" value="0 (終了)"/>'
        f'<text><text-style ref="ts{n}">{escape(item["text"])}</text-style></text>'
        f'<text-style-def id="ts{n}"><text-style font="{style["font"]}" fontSize="{size}" fontFace="{style["face"]}" '
        f'fontColor="0 0 0 1" {"bold=" + chr(34) + "1" + chr(34) + " " if style["face"] == "W8" else ""}{OUTLINE} '
        f'alignment="{style["align"]}"/></text-style-def></title>\n')


def at_span(item):
    """Length in frames between the rounded ends, so that neighbours neither overlap nor leave a gap."""
    return f'{(frame(item["end"]) - frame(item["start"])) * 100}/6000s'


def render(name, placement, audio, background, media_dir, film=None, copies={}):
    """`film` is a silent video, as long as the placement, to show instead of the still `background`.

    `copies` maps names of photos to the files to show in their place.
    """
    formats, assets, clips, ids, shapes = [], [], [], {}, {}
    url = lambda p: quoteattr("file://" + quote(str(Path(p).resolve())))

    def still(path, name):
        if path not in ids:
            i = ids[path] = f"a{len(ids) + 1}"
            w, h = photos.size(path)
            formats.append(f'<format id="f{i}" name="FFVideoFormatRateUndefined" width="{w}" height="{h}"/>\n')
            assets.append(f'<asset id="{i}" name={quoteattr(name)} start="0s" duration="0s" hasVideo="1" '
                          f'format="f{i}" videoSources="1"><media-rep kind="original-media" src={url(path)}/></asset>\n')
        return ids[path]

    def video(path):
        if path not in ids:
            i = ids[path] = f"a{len(ids) + 1}"
            kinds, length = probe(path)
            v, a = kinds["video"], kinds.get("audio")
            shape = video_format(v)
            if not shape:
                raise ValueError(f'{path.name}: {v["r_frame_rate"]} frames per second is not supported')
            step = 1 / RATES[shape[2]]
            if shape not in shapes:
                shapes[shape] = f"clip{len(shapes) + 1}"
                known = 'name="FFVideoFormat1080p2997" ' if shape == (1920, 1080, "29.97") else ""
                formats.append(f'<format id="{shapes[shape]}" {known}frameDuration="{_time(step)}" width="{shape[0]}" '
                               f'height="{shape[1]}" colorSpace="1-1-1 (Rec. 709)"/>\n')
            code = v.get("tags", {}).get("timecode", "00:00:00:00")
            frames = frame_count(v, length)
            start = timecode_frames(code, float(RATES[shape[2]])) * step
            sound = (f'hasAudio="1" audioSources="1" audioChannels="{a["channels"]}" audioRate="{a["sample_rate"]}" '
                     if a else "")
            assets.append(f'<asset id="{i}" name={quoteattr(path.stem)} start="{_time(start)}" '
                          f'duration="{_time(frames * step)}" hasVideo="1" format="{shapes[shape]}" videoSources="1" '
                          f'{sound}><media-rep kind="original-media" src={url(path)}/></asset>\n')
            ids[path, "info"] = start, step, ";" in code, frames, bool(a), shape
        return ids[path], *ids[path, "info"]

    end = placement["end"]
    kinds, length = probe(audio)
    sound = kinds["audio"]
    if film:
        i, start, _, _, _, _, shape = video(Path(film))
        clips.append(f'<asset-clip ref="{i}" lane="{BACKGROUND}" offset="0s" name="背景" start="{_time(start)}" '
                     f'duration="{at(end)}" format="{shapes[shape]}" tcFormat="NDF"/>\n')
    else:
        clips.append(f'<video ref="{still(Path(background), Path(background).stem)}" lane="{BACKGROUND}" offset="0s" name="背景" '
                     f'start="{STILL_START}" duration="{at(end)}"/>\n')
    for m in placement["media"]:
        path = Path(media_dir) / m["file"]
        span = at_span(m)
        head = f'lane="{MEDIA}" offset="{at(m["start"])}" name={quoteattr(path.stem)}'
        if path.suffix.lower() in VIDEO:
            i, start, step, drop, frames, has_audio, shape = video(path)
            first = round(Fraction(m["src"]) / step)
            last = floor(frames - Fraction(frame(m["end"]) - frame(m["start"]), FPS) / step)
            if last < 0 or first > last + 2:  # up to two frames come from rounding
                raise ValueError(f"{path.name}: {m['src']}s is too late for this clip")
            first = min(first, last)
            clips.append(f'<asset-clip ref="{i}" {head} start="{_time(start + first * step)}" duration="{span}" '
                         f'format="{shapes[shape]}" tcFormat="{"DF" if drop else "NDF"}" audioRole="dialogue">'
                         + (f'<conform-rate srcFrameRate="{shape[2]}"/>' if shape[2] != "60" else "") +
                         f'{"<adjust-volume amount=" + chr(34) + "-96dB" + chr(34) + "/>" if has_audio else ""}'
                         f'</asset-clip>\n')
        else:
            x, y = m.get("position", (0, 0))
            s = m.get("scale", 1)
            clips.append(f'<video ref="{still(copies.get(m["file"], path), path.stem)}" {head} start="{STILL_START}" duration="{span}">'
                         f'<adjust-transform position="{x} {y}" scale="{s} {s}"/></video>\n')
    titles = [(c, CHAPTER_STYLE, CHAPTER) for c in placement["chapters"]]
    titles += [(c, CAPTION_STYLE, CAPTION) for c in placement["captions"]]
    clips += [_title(c, style, lane, n) for n, (c, style, lane) in enumerate(titles, 1)]

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.15">\n<resources>\n'
        '<format id="seq" name="FFVideoFormat1080p60" frameDuration="100/6000s" width="1920" height="1080" '
        'colorSpace="1-1-1 (Rec. 709)"/>\n<format id="none" name="FFVideoFormatRateUndefined"/>\n'
        + "".join(formats) +
        f'<asset id="audio" name={quoteattr(Path(audio).stem)} start="0s" duration="{int(length * FPS) * 100}/6000s" '
        f'hasAudio="1" audioSources="1" audioChannels="{sound["channels"]}" audioRate="{sound["sample_rate"]}">'
        f'<media-rep kind="original-media" src={url(audio)}/></asset>\n' + "".join(assets) +
        '<effect id="custom" name="カスタム" '
        'uid=".../Titles.localized/Build In:Out.localized/Custom.localized/Custom.moti"/>\n'
        f'</resources>\n<library>\n<event name={quoteattr(name)}>\n<project name={quoteattr(name)}>\n'
        f'<sequence format="seq" duration="{at(end)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" '
        f'audioRate="48k">\n<spine>\n<asset-clip ref="audio" offset="0s" name={quoteattr(Path(audio).stem)} '
        f'duration="{at(end)}" format="none" tcFormat="NDF" audioRole="dialogue">\n' + "".join(clips) +
        '</asset-clip>\n</spine>\n</sequence>\n</project>\n</event>\n</library>\n</fcpxml>\n')
