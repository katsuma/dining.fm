"""Compare a placement with a project exported from Final Cut Pro."""

import re
import unicodedata
import xml.etree.ElementTree as ET

NEAR = 3.0  # seconds two items may be apart and still be the same decision


def seconds(value):
    a, _, b = (value or "0s").rstrip("s").partition("/")
    return int(a) / int(b or 1)


def load(path):
    """{media: [{file, start, end, src}], captions: [{text, start, end}]} of the first project."""
    root = ET.parse(path).getroot()
    assets = {a.get("id"): a for a in root.iter("asset")}
    media, captions = [], []

    def visit(clip, start):
        span = {"start": start, "end": start + seconds(clip.get("duration"))}
        if clip.tag == "title":
            style = next(s for s in clip.iter("text-style") if s.get("fontSize"))
            if style.get("alignment") != "right":  # right-aligned titles are chapter names
                captions.append(span | {"text": "".join(clip.find("text").itertext()).strip()})
        elif clip.tag in ("video", "asset-clip"):
            asset = assets[clip.get("ref")]
            if clip.get("lane") != "1":
                src = seconds(clip.get("start")) - seconds(asset.get("start")) if clip.tag == "asset-clip" else None
                media.append(span | {"file": asset.get("name"), "src": src})

    for main in root.find(".//spine"):  # several clips if the audio was cut
        shift = seconds(main.get("offset")) - seconds(main.get("start"))  # offsets inside count from the clip's own start
        for clip in main:
            start = shift + seconds(clip.get("offset"))
            if clip.tag == "spine":
                for inner in clip:
                    if inner.tag != "transition":
                        visit(inner, start + seconds(inner.get("offset")))
            elif clip.get("lane"):
                visit(clip, start)
    return {"media": media, "captions": captions}


def _stem(name):
    """Final Cut names assets without their extension; a screenshot's own name holds dots."""
    return re.sub(r"\.(heic|png|jpe?g|webp|avif|mp4|mov)$", "", unicodedata.normalize("NFC", name), flags=re.I)


def _letters(text):
    text = re.sub(r"\W", "", text).replace("㎡", "平米").lower()
    return {text[i:i + 2] for i in range(len(text) - 1)} or {text}


def compare(placement, truth):
    end = placement["end"]
    near = lambda a, b: a["start"] < b["end"] + NEAR and b["start"] < a["end"] + NEAR
    result = {}
    tests = {
        "photos": lambda a, b: _stem(a["file"]) == _stem(b["file"]),
        "videos": lambda a, b: _stem(a["file"]) == _stem(b["file"]),
        "captions": lambda a, b: bool(_letters(a["text"]) & _letters(b["text"])),
    }
    clip = lambda items, video: [i for i in items if (i.get("src") is not None) == video]
    groups = {"photos": (clip(placement["media"], False), clip(truth["media"], False)),
              "videos": (clip(placement["media"], True), clip(truth["media"], True)),
              "captions": (placement["captions"], truth["captions"])}
    for kind, (mine, theirs) in groups.items():
        rest, both, only = [t for t in theirs if t["start"] < end], [], []
        for m in mine:
            hit = next((t for t in rest if near(m, t) and tests[kind](m, t)), None)
            if hit:
                rest.remove(hit)
                both.append((m, hit))
            else:
                only.append(m)
        result[kind] = {"both": both, "mine": only, "theirs": rest}
    return result
