"""Read what the editor wants on screen from a hand-written text file, and write a first draft of it.

    指定以外: 自動                          (or なし: only what is written here)
    [素材メモ]        file = what it shows
    [使いたい素材]    file 2-8秒 @ scene
    [出したい字幕]    text @ scene

A scene is a time (8:49 or 8:49-8:57), words that are said, or テーマ曲. Options follow
it after " / ": 4秒, 2回目, 上, 下. Nothing is ever dropped silently: what cannot be
placed as written ends up in `problems`.
"""

import re
import unicodedata

from .speech import clock
from .timeline import VIDEO

NAME = "動画の指定.txt"
SECTIONS = {"素材メモ": "memo", "使いたい素材": "media", "出したい字幕": "captions"}
THEME = re.compile(r"^テーマ曲\s*(\d+)?$")
SHOT, CAPTION, SHORTEST = 5.0, 3.0, 1.0  # seconds

_NUMBER = r"\d+(?::\d+){0,2}(?:\.\d+)?"
_DASH = r"\s*(?:-|–|~|〜|から)\s*"
_RANGE = re.compile(rf"^(.*?)[\s(]+({_NUMBER})(?:秒)?{_DASH}({_NUMBER})\s*秒?\s*\)?$")
_TIME = re.compile(rf"^(\d+(?::\d+){{1,2}}(?:\.\d+)?)(?:{_DASH}(\d+(?::\d+){{1,2}}(?:\.\d+)?))?$")
_USABLE = re.compile(r"\s*\(([\d.]+秒)?[、,]?\s*(?:使えそう\s*([\d.\-、, ]*))?秒?\)\s*$")


def _tidy(text):
    text = unicodedata.normalize("NFC", text)
    return text.translate(str.maketrans("＠＝（）／：［］～０１２３４５６７８９", "@=()/:[]~0123456789")).strip()


def _seconds(text):
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


class Files:
    """Finds a file by its name, or by any part of it that only one file has."""

    def __init__(self, names):
        self.names = {unicodedata.normalize("NFKC", n): n for n in names}

    def find(self, written):
        want = unicodedata.normalize("NFKC", written).strip().lower()
        if not want:
            return []
        stem = lambda n: n.rsplit(".", 1)[0]
        for same in (lambda n: want in (n, stem(n)), lambda n: want in re.split(r"[_\s.\-]+", n), lambda n: want in n):
            hits = [real for name, real in self.names.items() if same(name.lower())]
            if hits:
                return hits
        return []


def read(text, files):
    """{fill, memo: {file: {what, usable?}}, media: [...], captions: [...], problems: [...]}."""
    out = {"fill": None, "memo": {}, "media": [], "captions": [], "problems": []}
    section = None
    for number, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = _tidy(line)
        say = lambda message: out["problems"].append(f"{number}行目「{line}」: {message}")
        if not line or line.startswith("#"):
            continue
        if m := re.match(r"^\[(.+)\]$", line):
            section = SECTIONS.get(m[1].strip())
            if not section:
                say(f"知らない見出しです。使えるのは {'・'.join(SECTIONS)}")
            continue
        if m := re.match(r"^指定以外\s*:\s*(\S+)$", line):
            out["fill"] = {"自動": True, "なし": False}.get(m[1])
            if out["fill"] is None:
                say("「自動」か「なし」と書いてください")
            continue
        if section is None:
            say("見出しの前か、知らない見出しの下にあるため使っていません")
        elif section == "memo":
            _memo(line, files, out, say)
        else:
            _wish(line, section, files, out, say, number)
    return out


def _one(written, files, say):
    hits = files.find(written)
    if len(hits) == 1:
        return hits[0]
    if hits:
        say(f"「{written}」に当てはまるファイルが{len(hits)}個あります({'、'.join(hits[:4])}{' ほか' if len(hits) > 4 else ''})。使っていません")
    else:
        say(f"「{written}」というファイルが素材フォルダにありません。使っていません")


def _memo(line, files, out, say):
    name, mark, what = (p.strip() for p in line.partition("="))
    if not mark:
        return say("「ファイル名 = 説明」の形で書いてください。使っていません")
    file = _one(name, files, say)
    if not file:
        return
    if file in out["memo"]:
        say(f"{file} のメモが2つあります。あとに書いたほうを使います")
    memo = {}
    if m := _USABLE.search(what):
        what = what[:m.start()]
        if m[2]:
            spans = re.findall(r"([\d.]+)\s*-\s*([\d.]+)", m[2])
            memo["usable"] = [[float(a), float(b)] for a, b in spans if float(b) > float(a)]
    if what.strip():
        memo["what"] = what.strip()
    out["memo"][file] = memo


def _wish(line, kind, files, out, say, number):
    left, mark, right = (p.strip() for p in line.rpartition("@"))
    if not mark or not left or not right:
        return say("「内容 @ 場面」の形で書いてください。使っていません")
    scene, *options = (p.strip() for p in re.split(r"\s+/\s*|\s*/\s+", right))
    wish = {"line": number, "text": line, "scene": scene.strip("「」\"")}
    for o in options:
        if m := re.match(r"^([\d.]+)\s*秒$", o):
            wish["seconds"] = float(m[1])
        elif m := re.match(r"^(\d+)\s*回目$", o):
            wish["nth"] = int(m[1])
        elif o in ("上", "下"):
            wish["focus"] = {"上": "top", "下": "bottom"}[o]
        elif o:
            say(f"「/ {o}」の意味がわかりません(使えるのは 4秒、2回目、上、下)。この部分だけ無視します")
    if kind == "captions":
        out["captions"].append(wish | {"caption": left})
        return
    if not files.find(left) and (m := _RANGE.match(left)):
        left = m[1].strip()
        wish["src"] = [_seconds(m[2]), _seconds(m[3])]
    file = _one(left, files, say)
    if file:
        out["media"].append(wish | {"file": file})


def resolve(spec, speech, lengths, theme):
    """Turn wishes into timed items: ({media, captions, theme}, problems).

    `lengths` maps every video to its length, `theme` is the list of shots of the opening theme.
    """
    problems = []
    done = {"media": [], "captions": [], "theme": []}
    for kind in ("media", "captions"):
        items = []
        for w in spec[kind]:
            say = lambda message, w=w: problems.append(f"{w['line']}行目「{w['text']}」: {message}")
            item = {"by": "spec", "line": w["line"], "why": f"指定ファイル {w['line']}行目"}
            if kind == "media":
                item["file"] = w["file"]
                if w.get("focus"):
                    item["focus"] = w["focus"]
                room = _source(w, item, spec, lengths, say)
                if room is None:
                    continue
            else:
                item["text"], room = w["caption"], float("inf")
            if m := THEME.match(w["scene"]):
                if kind == "captions":
                    span = (theme[0][0], theme[0][0] + CAPTION) if theme else None
                elif theme:
                    if w.get("seconds"):
                        say("テーマ曲では曲に合わせて長さを決めるため、秒数は使っていません")
                    done["theme"].append(item | {"slot": int(m[1]) - 1 if m[1] else None, "room": room, "text": w["text"]})
                    continue
                if not theme:
                    say("テーマ曲の区間が見つからないため、使っていません")
                    continue
            else:
                span = _when(w, speech, say)
            if span is None:
                continue
            start, until = span
            if start >= speech.end:
                say(f"{clock(start)} は、今回作る範囲(0:00〜{clock(speech.end)})の外なので入れていません")
                continue
            natural = until - start if _TIME.match(w["scene"]) and until else None
            if w.get("seconds"):
                length = w["seconds"]
            elif natural:
                length = natural
            elif kind == "captions":
                length = min(4.0, max(CAPTION, (until or start) - start + 0.4))
            else:
                length = min(room, 8.0) if w.get("src") else SHOT
            if length > room + 0.05:
                say(f"動画の残りが{room:.1f}秒しかないため、{length:.1f}秒を{room:.1f}秒に縮めました")
                length = room
            item |= {"start": round(start, 3), "end": round(min(start + length, speech.end), 3)}
            if start + length > speech.end + 0.05:
                say(f"今回作る範囲の終わり {clock(speech.end)} で切りました")
            items.append(item | {"text": item.get("text", w["text"])})
        done[kind] = _apart(items, kind, problems)
    return done, problems


def _source(w, item, spec, lengths, say):
    """Set where the video starts; return how many seconds there are from there."""
    if w["file"] not in lengths:
        if "src" in w:
            say("写真には使う区間がないため、区間は無視します")
            w.pop("src")
        return float("inf")
    length = lengths[w["file"]]
    if "src" in w:
        a, b = w["src"]
        if a >= length - SHORTEST or b <= a:
            say(f"使う区間が動画(長さ{length:.1f}秒)に収まりません。使っていません")
            return None
        if b > length:
            say(f"動画は{length:.1f}秒しかないため、区間の終わりを合わせました")
        item["src"] = a
        return min(b, length) - a
    usable = spec["memo"].get(w["file"], {}).get("usable")
    item["src"] = min(usable[0][0], max(0.0, length - SHOT)) if usable else 0.0
    return length - item["src"]


def _when(w, speech, say):
    """(start, end or None) of a scene."""
    if m := _TIME.match(w["scene"]):
        a, b = _seconds(m[1]), _seconds(m[2]) if m[2] else None
        if b is not None and b <= a:
            say("終わりの時刻が始まりより前です。始まりだけを使います")
            b = None
        return a, b
    found = speech.find(w["scene"])
    if not found:
        like = speech.similar(w["scene"])
        hint = f"。近い言葉は {clock(like[1])} の「{like[0]}」" if like else ""
        return say(f"「{w['scene']}」は会話に出てきません{hint}。使っていません")
    nth = w.get("nth", 1)
    if nth > len(found):
        return say(f"「{w['scene']}」は{len(found)}回しか出てきません({_times(found)})。使っていません")
    if len(found) > 1 and "nth" not in w:
        say(f"「{w['scene']}」は{len(found)}回出てきます({_times(found)})。1回目に置きました。変えるには「/ 2回目」のように書きます")
    return found[nth - 1]


def _times(found):
    return "、".join(clock(s) for s, _ in found[:8]) + (" ほか" if len(found) > 8 else "")


def _apart(items, kind, problems):
    """No two on screen at once: the earlier one gives way, and what is left too short is reported."""
    out = []
    for i in sorted(items, key=lambda i: (i["start"], i["line"])):
        if out and out[-1]["end"] > i["start"] + 0.01:
            last = out[-1]
            both = f"{last['line']}行目「{last['text']}」と{i['line']}行目「{i['text']}」が {clock(i['start'])} で重なります"
            if i["start"] - last["start"] >= SHORTEST:
                last["end"] = i["start"]
                problems.append(f"{both}。前のほうを {clock(i['start'])} で終わらせました")
            elif i["end"] - last["end"] >= SHORTEST:
                if "src" in i:
                    i["src"] = round(i["src"] + last["end"] - i["start"], 3)
                i["start"] = last["end"]
                problems.append(f"{both}。あとのほうを {clock(last['end'])} から始めました")
            else:
                problems.append(f"{both}。{i['line']}行目は入れていません")
                continue
        out.append(i)
    return out


HEAD = """\
# {title}の動画の指定ファイル
#
# このファイルを「{name}」という名前で素材フォルダに置くと、書いたとおりに素材と字幕が入ります。
# 「#」で始まる行は無視されます。いらない行は消して構いません。どの項目も書かなくてかまいません。

# 書いていない部分をどうするか。 自動 = 自動で補う / なし = 書いたものだけで作る
指定以外: 自動

[使いたい素材]
# 素材 @ 場面        場面は、時刻(8:49 や 8:49-8:57)か、会話に出る言葉か、テーマ曲。
# ファイル名は、0036 のように、ほかと区別できる一部だけでもかまいません。
# 例(先頭の # を消すと有効になります):
{media}

[出したい字幕]
# 字幕 @ 場面
# 例:
# いちばんの決め手 @ 決め手になったのが
# 意外と近い @ 6:23-6:26

# 場面のあとに「 / 」で区切って、次のことも書けます。
#   / 4秒      出しておく長さ
#   / 2回目    同じ言葉が何度も出るとき、何回目か
#   / 上       縦に長い写真で、上のほうを残す(下 もあり)

[素材メモ]
# 自動で書いた説明です。違うところだけ直してください。配置を自動で補うときに使います。
# かっこの中は動画の長さと、使えそうな区間(秒)です。区間も直せます。
{memo}
"""


def template(items, title):
    """A file the editor only has to correct."""
    span = lambda u: f"{u[0]:.0f}-{u[1]:.0f}"
    files = Files([i["file"] for i in items])

    def short(item):
        """The name without its extension, if that still means only this file."""
        stem = item["file"].rsplit(".", 1)[0]
        return stem if files.find(stem) == [item["file"]] else item["file"]
    memo = []
    for i in items:
        extra = f" ({i['length']:.0f}秒、使えそう {'、'.join(map(span, i['usable'])) or 'なし'})" if i["video"] else ""
        memo.append(f"{short(i)} = {i['what'].replace('=', ' ')}{extra}")
    photo = next((i for i in items if not i["video"]), None)
    video = next((i for i in items if i["video"] and i["usable"]), None)
    selfie = next((i for i in items if i["faces"] == "hosts"), video)
    media = ([f"# {short(photo)} @ 会話に出る言葉"] if photo else []) + (
        [f"# {short(video)} {span(video['usable'][0])}秒 @ 9:34-9:38", f"# {short(selfie)} @ テーマ曲"] if video else [])
    return HEAD.format(title=title, name=NAME, media="\n".join(media), memo="\n".join(memo))


def is_video(name):
    return "." + name.rsplit(".", 1)[-1].lower() in VIDEO
