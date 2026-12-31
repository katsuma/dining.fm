"""Run with: uv run --python 3.12 --with pytest --with numpy --with pillow pytest tests/videocut"""

import importlib.util
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from fractions import Fraction
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS / "lib"))
sys.dont_write_bytecode = True

from videocut import compare, materials, montage, photos, place, preview, spec, theme, timeline  # noqa: E402
from videocut import ask as materials_ask  # noqa: E402
from videocut.names import fitted  # noqa: E402
from videocut.speech import Speech, clock  # noqa: E402

loader = SourceFileLoader("video_rough_cut", str(SCRIPTS / "video-rough-cut"))
cli = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(cli)

SLOTS = [(10.0 + 2 * k, 12.0 + 2 * k) for k in range(8)]


def scene(file, kind, where=None, faces="none", video=True, usable=((0, 9),)):
    return {"file": file, "kind": kind, "place": where or file, "faces": faces, "video": video, "length": 9.0,
            "usable": [list(u) for u in usable] if video else [], "what": file, "mood": "", "focus": "center"}


def arranged(items, slots=SLOTS, fixed=(), proposed=None, body=()):
    shots = montage.arrange(slots, list(fixed), items, proposed or {}, set(body))
    return [s and s[1] for s in shots]


# The opening theme

def test_a_place_and_a_kind_appear_once_when_there_is_enough_material():
    kinds = ["hosts", "street", "view", "exterior", "interior", "goods", "meal", "transport"]
    items = [scene(f"{k}{n}", k, "same table" if k == "meal" else None) for k in kinds for n in range(3)]
    # Claude insists on meals; the rule wins.
    wish = {f"meal{n}": (None, n, 0, "") for n in range(3)}
    got = arranged(items, proposed=wish)
    assert sorted(i["kind"] for i in got) == sorted(kinds)


def test_what_must_come_back_is_kept_apart_by_another_kind():
    items = [scene(f"meal{n}", "meal") for n in range(4)] + [scene(f"shop{n}", "exterior") for n in range(4)]
    kinds = [i["kind"] for i in arranged(items)]
    assert all(a != b for a, b in zip(kinds, kinds[1:]))


def test_a_kind_that_dominates_is_spread_over_the_theme():
    items = [scene(f"cake{n}", "goods", video=False) for n in range(5)] + [
        scene(k, k, video=False) for k in ("other", "meal", "screen")]
    kinds = [i["kind"] for i in arranged(items)]
    assert sum(a == b for a, b in zip(kinds, kinds[1:])) == 1  # five of eight cannot do better


def test_a_place_does_not_come_back_while_there_are_others():
    items = [scene("a1", "meal", "inn"), scene("a2", "interior", "inn"), scene("b", "street"), scene("c", "view"),
             scene("d", "exterior")]
    assert sorted(i["place"] for i in arranged(items, SLOTS[:4])) == ["b", "c", "d", "inn"]


def test_shots_of_the_spec_count_as_scenes_and_stay():
    fixed = [{"file": "meal0", "start": 12.0, "end": 14.0}]
    items = [scene("meal0", "meal"), scene("meal1", "meal"), scene("x", "street"), scene("y", "exterior")]
    got = arranged(items, [SLOTS[0], SLOTS[2]], fixed)
    assert {i["file"] for i in got} == {"x", "y"}


def test_faces_of_others_and_clips_that_are_too_short_are_never_chosen():
    items = [scene("face", "meal", faces="others_large"), scene("short", "view", usable=((0, 1),)), scene("ok", "street")]
    assert [i and i["file"] for i in arranged(items, SLOTS[:2])].count("ok") == 1
    assert {i["file"] for i in arranged(items, SLOTS[:2]) if i} == {"ok"}


def test_claudes_choice_is_followed_when_no_rule_speaks_against_it():
    items = [scene(c, k) for c, k in zip("abcd", ("street", "view", "meal", "goods"))]
    wish = {c: (None, k, 1.5, "why") for k, c in enumerate("dbca")}
    assert [i["file"] for i in arranged(items, SLOTS[:4], proposed=wish)] == list("dbca")


def suggest(monkeypatch, items, slots=SLOTS, fixed=(), error=None, body=None):
    def ask(*_, **__):
        if error:
            raise RuntimeError(error)
        return {"shots": [], "others": []}
    monkeypatch.setattr(montage, "ask", ask)
    problems = []
    return montage.suggest(slots, list(fixed), items, body or {}, "", "m", None, problems), problems


def test_few_materials_are_held_longer(monkeypatch):
    items = [scene(f"p{n}", k, video=False) for n, k in enumerate(("street", "meal", "goods"))]
    shots, _ = suggest(monkeypatch, items)
    assert len(shots) == 3 and {s["file"] for s in shots} == {"p0", "p1", "p2"}
    assert all(s["end"] - s["start"] <= montage.LONGEST for s in shots)
    assert suggest(monkeypatch, [])[0] == []


def test_the_theme_is_filled_even_if_claude_does_not_answer(monkeypatch):
    items = [scene(f"v{n}", k) for n, k in enumerate(list(materials.KINDS)[:8])]
    shots, problems = suggest(monkeypatch, items, error="down")
    assert len(shots) == 8 and len(problems) == 1


def test_the_theme_shows_another_part_of_a_video_than_the_talk(monkeypatch):
    shots, _ = suggest(monkeypatch, [scene("a", "view", usable=((0, 9),))], SLOTS[:1], body={"a": [(0, 5)]})
    assert shots[0]["src"] >= 5
    shots, _ = suggest(monkeypatch, [scene("a", "view", usable=((0, 3),))], SLOTS[:1], body={"a": [(0, 5)]})
    assert shots[0]["file"] == "a"  # better than nothing


def test_shots_of_the_spec_without_a_number_are_spread_out():
    wish = lambda f, slot=None: {"file": f, "slot": slot, "room": 9, "line": 1, "text": f}
    problems = []
    got = montage.theme_fixed([wish("a", 0), wish("b"), wish("c")], SLOTS, True, problems)
    at = {g["file"]: SLOTS.index((g["start"], g["end"])) for g in got}
    assert at["a"] == 0 and at["b"] > 1 and at["c"] - at["b"] > 1 and not problems
    montage.theme_fixed([wish(str(n)) for n in range(9)], SLOTS, True, problems)
    assert len(problems) == 1


def test_remaining_repetition_is_reported():
    items = [scene("a", "meal", "inn"), scene("b", "meal", "inn"), scene("c", "street")]
    shots = lambda names: [{"file": f, "start": k} for k, f in enumerate(names)]
    assert montage.repeats(shots("ac"), items) == []
    assert len(montage.repeats(shots("acb"), items)) == 1
    assert len(montage.repeats(shots("abc"), items)) == 2


def test_shots_without_a_beat_fill_the_theme():
    got = theme.even((50.0, 76.0))
    assert got[0][0] == 50 and got[-1][1] == 76 and all(a[1] == b[0] for a, b in zip(got, got[1:]))
    assert all(2 < b - a < 3.5 for a, b in got)


def test_beats_of_a_click_track_are_found(monkeypatch):
    rate, rng = theme.RATE, np.random.default_rng(0)
    x = rng.standard_normal(30 * rate).astype(np.float32) * 1e-4
    for k in range(46):
        at = int((2 + 0.6 * k) * rate)
        x[at:at + 600] += np.exp(-np.arange(600) / 120) * np.sin(np.arange(600) * (0.05 if k % 4 else 0.02)) * (1 if k % 4 else 2)
    monkeypatch.setattr(theme.audio, "load", lambda path, r: x)
    got = theme.analyse("x", (1.0, 29.0))
    assert got["bpm"] == pytest.approx(100, abs=0.3)
    assert max(abs((b - 2) / 0.6 - round((b - 2) / 0.6)) for b in got["beats"]) < 0.05
    monkeypatch.setattr(theme.audio, "load", lambda path, r: np.zeros(30 * rate, np.float32))
    with pytest.raises(RuntimeError):
        theme.analyse("x", (1.0, 29.0))


def test_a_dull_scene_is_better_than_a_kind_that_comes_back():
    items = [scene("s1", "street"), scene("s2", "street"), scene("v", "view"), scene("p", "screen", video=False)]
    assert sorted(i["kind"] for i in arranged(items, SLOTS[:3])) == ["screen", "street", "view"]


def test_footage_of_the_talk_comes_back_if_the_rest_is_too_short(monkeypatch):
    shots, _ = suggest(monkeypatch, [scene("a", "view", usable=((0, 9),))], SLOTS[:1], body={"a": [(0, 7.5)]})
    assert [s["file"] for s in shots] == ["a"] and shots[0]["src"] + 2 <= 9


def test_shots_are_not_held_longer_than_the_videos_last(monkeypatch):
    shots, _ = suggest(monkeypatch, [scene("a", "view", usable=((0, 2),))])
    assert [s["end"] - s["start"] for s in shots] == [2]
    shots, _ = suggest(monkeypatch, [scene("a", "view", usable=((0, 2),)), scene("b", "meal", video=False)])
    assert sorted(s["end"] - s["start"] for s in shots)[0] == 2 and len(shots) == 2


# The spec

def said(*texts, end=100.0):
    words = [{"text": t, "at": 10.0 * k, "until": 10.0 * k + 1, "seg": k, "line": k} for k, t in enumerate(texts)]
    return Speech(words, [], end)


def resolved(text, speech=None, names=("IMG_1.HEIC", "IMG_2.HEIC", "CLIP_0036_D.MP4"), slots=()):
    wishes = spec.read(text, spec.Files(names))
    done, problems = spec.resolve(wishes, speech or said("最初の話", "駅から近い", "また駅から"), {"CLIP_0036_D.MP4": 12.0}, slots)
    return done, wishes["problems"] + problems


def test_a_spec_is_placed_as_written():
    done, problems = resolved("[使いたい素材]\n0036 2-8秒 @ 0:30\nIMG_1 @ 近い / 4秒\n[出したい字幕]\n駅近 @ 0:50-0:53")
    assert not problems
    clip = next(m for m in done["media"] if "src" in m)
    assert (clip["start"], clip["end"], clip["src"]) == (30, 36, 2)
    photo = next(m for m in done["media"] if "src" not in m)
    assert photo["start"] == 10 and photo["end"] == 14
    assert [(c["text"], c["start"], c["end"]) for c in done["captions"]] == [("駅近", 50, 53)]


@pytest.mark.parametrize("line, about", [
    ("NOPE @ 0:30", "ありません"), ("IMG @ 0:30", "2個"), ("IMG_1 @ 言っていない", "出てきません"),
    ("IMG_1 @ 駅から", "2回"), ("IMG_1 @ 駅から / 5回目", "しか"), ("IMG_1 @ 9:00", "外"), ("IMG_1", "形で"),
    ("0036 50-60 @ 0:30", "収まりません"), ("IMG_1 @ テーマ曲", "テーマ曲")])
def test_nothing_in_a_spec_is_dropped_silently(line, about):
    _, problems = resolved("[使いたい素材]\n" + line)
    assert len(problems) == 1 and about in problems[0]


def test_an_empty_spec_is_fine():
    done, problems = resolved("")
    assert not problems and done == {"media": [], "captions": [], "theme": []}


def test_a_template_can_be_read_back():
    items = [scene("IMG_1.HEIC", "view", video=False), scene("CLIP_0036_D.MP4", "street")]
    got = spec.read(spec.template(items, "1 回"), spec.Files([i["file"] for i in items]))
    assert not got["problems"] and got["fill"] is True and set(got["memo"]) == {i["file"] for i in items}
    assert spec.template([], "1 回")
    names = ["IMG_1.HEIC", "IMG_1.MOV", "IMG_2.HEIC"]  # a live photo has both
    text = spec.template([scene(n, "view", video=n.endswith("MOV")) for n in names], "1 回")
    got = spec.read(text, spec.Files(names))
    assert not got["problems"] and set(got["memo"]) == set(names) and "\nIMG_2 = " in text


# Placement

def test_the_whole_conversation_is_asked_about_once():
    lines = [(n, {"start": 7.0 * n, "end": 7.0 * n + 5, "text": ""}) for n in range(300)]
    parts = place._parts(lines)
    assert [x for p in parts for x in p] == lines
    assert len(parts) == 3 and all(p[-1][1]["end"] - p[0][1]["start"] < 1.5 * place.PART for p in parts)
    assert place._parts([]) == []


def test_a_caption_is_shown_once_and_failures_are_reported(monkeypatch):
    def ask(prompt, schema, *_, **__):
        if "media" in schema["properties"]:
            raise RuntimeError("down")
        entry = {"text": "駅近", "quote": "駅から", "why": "", "confidence": "high"}
        return {"captions": [entry | {"line": 1}, entry | {"line": 2}]}
    monkeypatch.setattr(place, "ask", ask)
    problems = []
    media, captions, spare = place.suggest(
        said("最初の話", "駅から近い", "また駅から"), [scene("a", "view")], {"media": [], "captions": [], "theme": []},
        "", None, "m", None, problems)
    assert media == [] and [c["start"] for c in captions] == [10] and len(spare) == 1
    assert len(problems) == 1 and "素材の配置" in problems[0]


def test_suggestions_give_way_to_the_spec():
    fixed = [{"start": 10, "end": 15, "file": "a"}]
    got = place.around(fixed, [{"start": 8, "end": 12, "file": "b", "src": 0}, {"start": 14, "end": 20, "file": "c", "src": 1}])
    assert [(i["file"], i["start"], i["end"]) for i in got] == [("b", 8, 10), ("a", 10, 15), ("c", 15, 20)]
    assert got[-1]["src"] == 2


def test_shots_of_the_theme_that_were_cut_or_dropped_are_told():
    opening = [{"start": 10, "end": 16, "file": "cut"}, {"start": 16, "end": 18, "file": "gone"}, {"start": 20, "end": 22, "file": "ok"}]
    shots = place.around([{"start": 12, "end": 14, "file": "x"}, {"start": 16, "end": 18, "file": "y"}], opening, 1)
    assert place.changed(opening, shots) == ["cut", "gone"]


def test_a_video_is_only_used_where_no_face_is_large(monkeypatch, tmp_path):
    items = [scene("a", "meal", faces="others_large", usable=((0, 3), (5, 8))), scene("b", "meal", faces="others_large"),
             scene("c", "view")]
    monkeypatch.setattr(materials, "_sheet", lambda path, times: materials.Image.new("RGB", (4, 4)))
    for name in "ab":
        (tmp_path / name).write_text("")
    monkeypatch.setattr(materials, "ask", lambda *a: a[-1]({"items": [{"file": "a", "bad": [1.0]}, {"file": "b", "bad": [4.0]}]}))
    a, b, c = materials.recheck(items, tmp_path, tmp_path, "m", [])
    assert a["usable"] == [[5, 8]] and a["faces"] == "others_small"
    assert b["faces"] == "others_large" and c is items[2]


# Description and time

FEED = "<p>紹介です。</p><p>■ チャプター</p><ul><li>00:00 はじめ</li><li>01:34 A &amp; B</li><li>1:02:03 おわり</li></ul>" \
       '<ul><li>店 / <a href="https://example.com/">https://example.com/</a></li></ul><p>各プラットフォームのURLはこちらから</p>'


def test_chapters_come_from_the_description_and_pause_during_the_theme():
    text = cli.plain_text(FEED)
    assert "http" not in text and "プラットフォーム" not in text and "店" in text
    got = [(c["start"], c["end"], c["text"]) for c in cli.chapters(text, 4000.0, [60.0, 86.0])]
    assert got == [(0, 60, "はじめ"), (94, 3723, "A & B"), (3723, 4000, "おわり")]
    assert [c[:2] for c in [(c["start"], c["end"]) for c in cli.chapters(text, 4000.0, [200.0, 226.0])]][1:3] == [(94, 200), (226, 3723)]
    assert cli.chapters("章なし", 100.0, None) == []


def test_clock_never_shows_sixty_seconds():
    assert clock(59.96) == "1:00.0" and clock(3725) == "62:05.0"


# The timeline

def stream(w=1920, h=1080, rate="30000/1001", **more):
    return {"codec_type": "video", "width": w, "height": h, "r_frame_rate": rate, "nb_frames": "300"} | more


@pytest.mark.parametrize("given, expected", [
    (stream(), (1920, 1080, "29.97")), (stream(3840, 2160, "60/1"), (3840, 2160, "60")),
    (stream(side_data_list=[{"rotation": -90}]), (1080, 1920, "29.97")), (stream(rate="15/1"), None)])
def test_formats_of_videos(given, expected):
    assert timeline.video_format(given) == expected


def test_everything_lies_on_the_frame_grid_and_formats_are_declared(monkeypatch, tmp_path):
    streams = {"a.mp4": stream(tags={"timecode": "01:00:00;00"}), "b.mov": stream(3840, 2160, "60/1"), "e.mp3": None}
    sound = {"codec_type": "audio", "channels": 2, "sample_rate": "48000"}
    monkeypatch.setattr(timeline, "probe", lambda p: ({"video": streams[Path(p).name], "audio": sound}, 60.0))
    monkeypatch.setattr(timeline.photos, "size", lambda p: (4000, 3000))
    placement = {"end": 60.0, "chapters": [{"start": 0, "end": 30.013, "text": "<章>"}],
                 "captions": [{"start": 1.337, "end": 4, "text": "字幕"}],
                 "media": [{"start": 2.001, "end": 5.5, "file": "a.mp4", "src": 1.0},
                           {"start": 6, "end": 8, "file": "b.mov", "src": 0.5}, {"start": 9, "end": 12, "file": "c.heic"}]}
    root = ET.fromstring(re.sub("<!DOCTYPE.*?>", "", timeline.render("N", placement, "e.mp3", "bg.png", tmp_path)))
    formats = {f.get("id") for f in root.iter("format")}
    assert all(e.get("format") in formats for e in root.iter() if e.get("format"))
    for clip in root.find(".//spine")[0]:
        for key in ("offset", "duration"):
            assert (Fraction(clip.get(key).rstrip("s")) * 60).denominator == 1
    assert [c.get("srcFrameRate") for c in root.iter("conform-rate")] == ["29.97"]


def test_a_clip_never_runs_past_its_last_frame(monkeypatch, tmp_path):
    sound = {"codec_type": "audio", "channels": 2, "sample_rate": "48000"}
    monkeypatch.setattr(timeline, "probe", lambda p: ({"video": stream(nb_frames="299"), "audio": sound}, 60.0))
    monkeypatch.setattr(timeline.photos, "size", lambda p: (1600, 900))
    length = timeline.video_length("a.mp4")
    assert length == pytest.approx(299 * 1001 / 30000)

    def source(src):
        placement = {"end": 60.0, "chapters": [], "captions": [], "media": [{"start": 2, "end": 6, "file": "a.mp4", "src": src}]}
        root = ET.fromstring(re.sub("<!DOCTYPE.*?>", "", timeline.render("N", placement, "e.mp3", "bg.png", tmp_path)))
        return next(Fraction(c.get("start").rstrip("s")) for c in root.iter("asset-clip") if c.get("name") == "a")
    for k in range(40):  # wherever rounding falls
        assert source(length - 4 - k / 1000) + 4 <= Fraction(299 * 1001, 30000)
    with pytest.raises(ValueError):
        source(length - 3.5)


def test_the_length_of_the_file_is_used_if_the_stream_has_none():
    bare = {k: v for k, v in stream().items() if k != "nb_frames"}
    assert timeline.frame_count(bare, 10.01) == 300
    assert timeline.frame_count(bare | {"duration": "5.005"}, 10.01) == 150
    assert timeline.frame_count(bare, 2.002) == 60
    assert timeline.frame_count(bare | {"duration": "1.001"}, 10.01) == 30


def test_a_video_without_stream_length_still_renders(monkeypatch, tmp_path):
    sound = {"codec_type": "audio", "channels": 2, "sample_rate": "48000"}
    bare = {k: v for k, v in stream().items() if k != "nb_frames"}
    monkeypatch.setattr(timeline, "probe", lambda p: ({"video": bare, "audio": sound}, 2.002))
    monkeypatch.setattr(timeline.photos, "size", lambda p: (1600, 900))
    placement = {"end": 2.0, "chapters": [], "captions": [],
                 "media": [{"start": 0, "end": 2, "file": "a.mp4", "src": 0}]}
    root = ET.fromstring(re.sub("<!DOCTYPE.*?>", "", timeline.render("N", placement, "e.mp3", "bg.png", tmp_path)))
    asset = next(a for a in root.iter("asset") if a.get("name") == "a")
    assert Fraction(asset.get("duration").rstrip("s")) == Fraction(60 * 1001, 30000)


def test_a_film_takes_the_place_of_the_still_background(monkeypatch, tmp_path):
    sound = {"codec_type": "audio", "channels": 2, "sample_rate": "48000"}
    monkeypatch.setattr(timeline, "probe", lambda p: (
        {"audio": sound} if Path(p).suffix == ".mp3" else {"video": stream(rate="60/1", nb_frames="3600")}, 60.0))
    monkeypatch.setattr(timeline.photos, "size", lambda p: (1280, 720))
    placement = {"end": 60.0, "chapters": [], "captions": [], "media": []}
    text = timeline.render("N", placement, "e.mp3", "bg.png", tmp_path, "film.mp4")
    root = ET.fromstring(re.sub("<!DOCTYPE.*?>", "", text))
    clip = root.find(".//spine")[0][0]
    assert (clip.tag, clip.get("lane"), clip.get("offset"), clip.get("duration")) == ("asset-clip", "1", "0s", "360000/6000s")
    assert "film.mp4" in text and "bg.png" not in text
    (tmp_path / "x.fcpxml").write_text(text)
    assert compare.load(tmp_path / "x.fcpxml")["media"] == []


def test_without_mouths_the_background_stays_still(monkeypatch, tmp_path):
    materials.Image.new("RGB", (1280, 720)).save(tmp_path / "bg.png")
    monkeypatch.setenv("MP3_DIR", str(tmp_path))
    args = SimpleNamespace(still_background=False, episode="1", out=tmp_path)
    moving, problem = cli.film(args, None, 10.0, tmp_path / "bg.png")  # no raw tracks
    assert moving is None and "静止画" in problem
    folder = tmp_path / "1.logicx" / "Media" / "Audio Files"
    folder.mkdir(parents=True)
    for name in ("katsuma #01.aif", "kotsuru #01.aif"):
        (folder / name).touch()
    (tmp_path / "1.mp3").touch()
    moving, problem = cli.film(args, None, 10.0, tmp_path / "bg.png")  # an illustration that is not known
    assert moving is None and "口の位置" in problem
    args.still_background = True
    assert cli.film(args, None, 10.0, tmp_path / "bg.png") == (None, None)


def test_a_shot_stays_inside_its_usable_part():
    item = scene("a", "view", usable=((0, 3.98), (6, 10)))
    assert place.within(item, 0, 4) == 6
    assert place.within(item, 0, 4.02) is None
    assert place.within(item, 3, 3) == pytest.approx(0.98)


def test_shots_of_the_theme_end_with_the_episode_range():
    assert theme.until(SLOTS, 100) == SLOTS
    assert theme.until(SLOTS, 13.5) == [(10, 12), (12, 13.5)]
    assert theme.until(SLOTS, 12.5) == [(10, 12)] and theme.until(SLOTS, 5) == []


def test_items_on_every_part_of_a_cut_audio_are_compared(tmp_path):
    photo = '<video ref="p" lane="2" offset="{}s" duration="4s"/>'
    path = tmp_path / "x.fcpxml"
    path.write_text(f'''<fcpxml><resources><asset id="p" name="photo"/></resources><spine>
        <asset-clip offset="0s" duration="10s">{photo.format(3)}</asset-clip>
        <asset-clip offset="10s" start="25s" duration="10s">{photo.format(27)}
          <spine lane="2" offset="30s">{photo.format(1).replace(' lane="2"', "")}</spine></asset-clip></spine></fcpxml>''')
    assert [m["start"] for m in compare.load(path)["media"]] == [3, 12, 16]


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe") and sys.platform == "darwin"), reason="needs ffmpeg and macOS")
def test_a_video_that_is_almost_16_9_is_rendered_at_full_size(tmp_path):
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", *a], check=True)
    run("-f", "lavfi", "-i", "testsrc=size=1920x1076:rate=30:duration=1", "-pix_fmt", "yuv420p", str(tmp_path / "a.mp4"))
    run("-f", "lavfi", "-i", "sine=duration=2", str(tmp_path / "a.wav"))
    materials.Image.new("RGB", (1280, 720)).save(tmp_path / "bg.png")
    placement = {"end": 1.0, "chapters": [], "captions": [], "media": [{"start": 0.2, "end": 0.8, "file": "a.mp4", "src": 0.1}]}
    preview.render(placement, tmp_path / "a.wav", tmp_path / "bg.png", tmp_path, tmp_path / "out.mp4", tmp_path / "work")
    parts = [timeline.probe(p)[0]["video"] for p in (tmp_path / "work").glob("part*.mp4")]
    assert len(parts) == 3 and {(v["width"], v["height"]) for v in parts} == {(1280, 720)}


@pytest.mark.skipif(not (shutil.which("ffmpeg") and sys.platform == "darwin"), reason="needs ffmpeg and macOS")
def test_the_preview_shows_the_film_at_the_right_time(tmp_path):
    run = lambda *a: subprocess.run(["ffmpeg", "-v", "error", *a], check=True, capture_output=True).stdout
    # It gets brighter by the second.
    run("-f", "lavfi", "-i", "color=black:size=1920x1080:rate=60:duration=4", "-vf", "geq=lum='40+40*floor(T)':cb=128:cr=128",
        "-pix_fmt", "yuv420p", str(tmp_path / "film.mp4"))
    run("-f", "lavfi", "-i", "sine=duration=4", str(tmp_path / "a.wav"))
    materials.Image.new("RGB", (1280, 720)).save(tmp_path / "bg.png")
    materials.Image.new("RGB", (900, 900), "white").save(tmp_path / "p.png")
    placement = {"end": 4.0, "chapters": [], "captions": [], "media": [{"start": 1.0, "end": 2.0, "file": "p.png"}]}
    preview.render(placement, tmp_path / "a.wav", tmp_path / "bg.png", tmp_path, tmp_path / "out.mp4", tmp_path / "work",
                   tmp_path / "film.mp4")
    for second in range(4):
        got = run("-ss", str(second + 0.5), "-i", str(tmp_path / "out.mp4"), "-frames:v", "1", "-vf",
                  "extractplanes=y,crop=8:8:0:0", "-f", "rawvideo", "-")
        assert abs(got[0] - (40 + 40 * second)) < 4


def test_short_captions_can_be_compared():
    one = {"end": 10, "media": [], "captions": [{"text": "麺", "start": 1, "end": 3}]}
    got = compare.compare(one, one)["captions"]
    assert len(got["both"]) == 1 and not got["mine"] and not got["theirs"]
    assert not compare.compare(one, one | {"captions": [{"text": "茶", "start": 1, "end": 3}]})["captions"]["both"]


# Photos of any kind

on_a_mac = pytest.mark.skipif(not (shutil.which("sips") and shutil.which("ffmpeg")), reason="needs sips and ffmpeg")
TURNS = {1: None, 3: Image.ROTATE_180, 6: Image.ROTATE_90, 8: Image.ROTATE_270}  # from what is seen to what is stored
NFD = unicodedata.normalize("NFD", "ダウンタイム.jpg")


def shot(path, orientation=1, size=(300, 400)):
    """A photo that is seen as red above blue."""
    image = Image.new("RGB", size, "blue")
    image.paste("red", (0, 0, size[0], size[1] // 2))
    if TURNS[orientation]:
        image = image.transpose(TURNS[orientation])
    exif = Image.Exif()
    exif[photos.ORIENTATION] = orientation
    if path.suffix == ".heic":
        image.save(path.with_suffix(".tmp.jpg"), exif=exif)
        subprocess.run(["sips", "-s", "format", "heic", path.with_suffix(".tmp.jpg"), "--out", path], check=True, capture_output=True)
        path.with_suffix(".tmp.jpg").unlink()
    else:
        image.save(path, exif=exif)
    return path


def upright(image):
    r, g, b = (image.convert("RGB").getpixel((image.width // 2, image.height * k // 8)) for k in (1, 7, 7))
    return r[0] > 200 > 60 > r[2] and b[2] > 200 > 60 > b[0]


def answering(answer, monkeypatch, *modules):
    """Claude, who answers with composed names. `answer` makes the answer from the schema's own name and the prompt."""
    asked = []

    def ask(prompt, schema, model, cache_dir, pictures=(), read=lambda a: a):
        asked.append((prompt, [caption for caption, _ in pictures]))
        return read(answer(schema, prompt, [caption for caption, _ in pictures]))
    for module in modules:
        monkeypatch.setattr(module, "ask", ask)
    return asked


def described(name, faces="none"):
    return {"file": name, "what": "絵", "usable": [], "faces": faces, "focus": "center", "mood": ""}


@on_a_mac
def test_names_with_separate_voiced_marks_are_matched(monkeypatch, tmp_path):
    shot(tmp_path / NFD)
    name, composed = next(p.name for p in tmp_path.iterdir()), unicodedata.normalize("NFC", NFD)
    assert name == NFD != composed

    def answer(schema, prompt, captions):
        assert NFD not in prompt and NFD not in captions
        if schema is materials.SCHEMA:
            return {"items": [described(composed)]}
        if schema is materials.GROUP_SCHEMA:
            return {"items": [{"file": composed, "place": "駅", "kind": "street"}]}
        if schema is materials.RECHECK_SCHEMA:
            return {"items": [{"file": composed, "bad": []}]}
        if schema is place.MEDIA_SCHEMA:
            return {"media": [{"file": composed, "src": 0, "line": 1, "quote": "駅から", "seconds": 5, "why": "", "confidence": "high"}]}
        if schema is montage.SCHEMA:
            return {"shots": [{"slot": 1, "file": composed, "src": 0, "why": "asked"}], "others": []}
        return {"captions": []}
    answering(answer, monkeypatch, materials, place, montage)
    problems = []
    items = materials.scan([tmp_path / NFD], tmp_path / "cache", "m", print, problems)
    items = materials.group(items, tmp_path, tmp_path / "cache", "m", problems)
    assert [(i["file"], i["place"]) for i in items] == [(NFD, "駅")]
    media, _, _ = place.suggest(said("最初の話", "駅から近い"), items, {"media": [], "captions": [], "theme": []}, "", None, "m",
                                None, problems)
    opening = montage.suggest(SLOTS[:1], [], items, {}, "", "m", None, problems)
    assert [m["file"] for m in media] == [NFD] and [(o["file"], o["why"]) for o in opening] == [(NFD, "asked")]
    monkeypatch.setattr(materials, "_sheet", lambda path, times: Image.new("RGB", (4, 4)))
    checked = materials.recheck([scene(NFD, "meal", faces="others_small")], tmp_path, tmp_path / "cache", "m", problems)
    assert checked[0]["usable"] == [[0, 9]] and not problems
    assert compare._stem(NFD) == compare._stem(composed)


@on_a_mac
@pytest.mark.parametrize("kind", ["heic", "jpg", "png", "webp", "avif"])
@pytest.mark.parametrize("orientation", TURNS)
def test_photos_are_seen_upright(tmp_path, kind, orientation):
    path = shot(tmp_path / f"a.{kind}", orientation)
    assert photos.size(path) == (300, 400)
    assert upright(photos.shrunk(path, 200)) and photos.shrunk(path, 200).size == (150, 200)
    if kind in ("heic", "jpg", "png"):
        assert upright(materials._picture(path))
    copy = photos.copy(path, tmp_path / "copies")
    assert photos.size(copy) == (300, 400) and photos.orientation(copy) == 1 and upright(Image.open(copy))


@on_a_mac
def test_an_upright_photo_is_shown_to_claude_as_before(tmp_path):
    path = shot(tmp_path / "a.heic", size=(1600, 1200))
    subprocess.run(["sips", "-s", "format", "jpeg", "-Z", "1000", path, "--out", tmp_path / "b.jpg"], check=True, capture_output=True)
    assert materials._jpeg(materials._picture(path)) == materials._jpeg(Image.open(tmp_path / "b.jpg"))
    assert photos.size(path) == (1600, 1200) and place.frame_photo(photos.size(path), "center") == {"scale": 1.35}


@on_a_mac
def test_timeline_and_preview_agree_on_photos_of_any_kind(tmp_path):
    folder, out = tmp_path / "media", tmp_path / "out"
    folder.mkdir()
    names = ["a.heic", "b.jpg", "c.webp", "d.avif"]
    for name in names:
        shot(folder / name, 6)
    before = {p.name: p.stat().st_mtime_ns for p in folder.iterdir()}
    problems = []
    found, copies = cli.files(folder, out, problems)
    assert found == names and set(copies) == {"c.webp", "d.avif"} and not problems
    media = [{"start": k, "end": k + 1, "file": n} for k, n in enumerate(names)]
    place.finish(media, [], lambda n: photos.size(copies.get(n, folder / n)), {})
    assert {m["scale"] for m in media} == {1}  # all of a tall photo is shown
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=4", tmp_path / "a.wav"], check=True)
    Image.new("RGB", (1280, 720), "white").save(tmp_path / "bg.png")
    placement = {"end": 4.0, "chapters": [], "captions": [], "media": media}
    text = timeline.render("N", placement, tmp_path / "a.wav", tmp_path / "bg.png", folder, copies=copies)
    root = ET.fromstring(re.sub("<!DOCTYPE.*?>", "", text))
    formats = {f.get("id"): (f.get("width"), f.get("height")) for f in root.iter("format")}
    assets = {a.get("name"): a for a in root.iter("asset")}
    assert all(formats[assets[n].get("format")] == ("300", "400") for n in "abcd")
    linked = {n: assets[n][0].get("src").rsplit(".", 1)[1] for n in "abcd"}
    assert linked == {"a": "heic", "b": "jpg", "c": "png", "d": "png"}
    preview.render(placement, tmp_path / "a.wav", tmp_path / "bg.png", folder, tmp_path / "o.mp4", tmp_path / "work", copies=copies)
    for k in range(4):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(k + 0.5), "-i", tmp_path / "o.mp4", "-frames:v", "1",
                        tmp_path / "f.png"], check=True)
        frame = Image.open(tmp_path / "f.png").convert("RGB")
        assert upright(frame) and min(frame.getpixel((300, 360))) > 240  # beside it
    assert {p.name: p.stat().st_mtime_ns for p in folder.iterdir()} == before
    assert cli.files(folder, out, problems)[1] == copies  # not made again


@on_a_mac
def test_odd_photos_from_the_web(tmp_path):
    folder = tmp_path / "media"
    folder.mkdir()
    Image.new("RGB", (30, 20), "red").save(folder / "really.jpg", "WEBP")
    clear = Image.new("RGBA", (30, 20), (0, 0, 0, 0))
    clear.save(folder / "clear.webp", lossless=True)
    (folder / "page.jpg").write_text("<html>")
    (folder / "page.webp").write_text("<html>")
    problems = []
    names, copies = cli.files(folder, tmp_path / "out", problems)
    assert names == ["clear.webp", "really.jpg"] == sorted(copies)
    assert Image.open(copies["clear.webp"]).getpixel((5, 5)) == (255, 255, 255)
    assert len(problems) == 1 and "2個" in problems[0] and "page.jpg" in problems[0]


@on_a_mac
@pytest.mark.parametrize("sorts", [True, False])
def test_photos_without_a_description_still_go_where_the_spec_puts_them(monkeypatch, tmp_path, sorts):
    folder, out = tmp_path / "media", tmp_path / "out"
    folder.mkdir()
    (out / "cache").mkdir(parents=True)
    names = [f"IMG_{n}.jpg" for n in range(8)]
    for name in names:
        shot(folder / name)
    (folder / spec.NAME).write_text("[使いたい素材]\nIMG_0 @ 0:30\nIMG_1 @ テーマ曲\n")

    def answer(schema, prompt, captions):
        if schema is materials.SCHEMA:
            if "IMG_0.jpg" in captions:  # the first group: only one of six is described
                return {"items": [described("IMG_2.jpg")]}
            return {"items": [described(c) for c in captions]}
        if schema is materials.GROUP_SCHEMA and sorts:
            return {"items": [{"file": n, "place": n, "kind": "street"} for n in names]}
        raise RuntimeError("down")
    answering(answer, monkeypatch, materials, place, montage)
    monkeypatch.setattr(cli, "hear", lambda *_: (said("最初の話", "駅から近い"), [10.0, 16.0], None))
    monkeypatch.setattr(cli, "description", lambda *_: "")
    Image.new("RGB", (1280, 720)).save(tmp_path / "bg.png")
    cli.make(SimpleNamespace(episode="1", name="N", out=out, media=folder, background=tmp_path / "bg.png", spec=None,
                             only_spec=False, fill=False, plan=True, model="m", take=None, still_background=True, no_preview=True))
    placement = cli.json.loads((out / "N.json").read_text())
    by = {m["file"]: m["by"] for m in placement["media"]}
    assert by["IMG_0.jpg"] == by["IMG_1.jpg"] == "spec"
    assert set(by) <= {"IMG_0.jpg", "IMG_1.jpg", "IMG_2.jpg", "IMG_6.jpg", "IMG_7.jpg"}  # others are not used by themselves
    report = (out / "N 確認.txt").read_text()
    line = next(l for l in report.splitlines() if "説明を付けられなかった" in l)
    assert "5個" in line and all(f"IMG_{n}.jpg" in line for n in (0, 1, 3, 4, 5))
    assert ("場所と種類を分けられず" in report) != sorts


def test_a_video_whose_faces_could_not_be_checked_is_not_used(monkeypatch, tmp_path):
    (tmp_path / "a").write_text("")
    monkeypatch.setattr(materials, "_sheet", lambda path, times: Image.new("RGB", (4, 4)))

    def answer(*_):
        raise RuntimeError("down")
    answering(answer, monkeypatch, materials)
    counted = []
    monkeypatch.setattr(materials.progress, "advance", lambda by=1, cached=None: counted.append(cached))
    problems = []
    items = materials.recheck([scene("a", "meal", faces="others_small")], tmp_path, tmp_path, "m", problems)
    assert len(problems) == 1 and "a" in problems[0]
    assert counted == [False]  # a failure is not an answer from the cache
    assert suggest(monkeypatch, items, SLOTS[:1])[0] == []


def test_answers_of_every_attempt_are_kept_but_only_a_full_one_is_cached(monkeypatch, tmp_path):
    batch = [{"file": n} for n in ("a.jpg", "b.jpg", "c.jpg")]

    def told(*replies):
        """What is known after Claude has described these files, one reply per attempt."""
        left, failed = list(replies), {}

        def run(command, **_):
            answer = {"items": [described(n) | {"mood": str(len(left))} for n in left.pop(0)]}
            return SimpleNamespace(returncode=0, stderr="", stdout=materials_ask.json.dumps({"type": "result", "structured_output": answer}))
        monkeypatch.setattr(materials_ask.subprocess, "run", run)
        found = materials._told(batch, lambda read: materials.ask("q", {}, "m", tmp_path, read=read), "description of", failed)
        return {n: a["mood"] for n, a in found.items()}, failed, left
    assert told(["a.jpg"], ["b.jpg"]) == ({"a.jpg": "1", "b.jpg": "0"}, {"c.jpg": "no description of c.jpg"}, [])
    assert told(["a.jpg", "b.jpg"], ["b.jpg", "c.jpg"]) == ({"a.jpg": "1", "b.jpg": "0", "c.jpg": "0"}, {}, [])
    assert not list(tmp_path.glob("*.json"))
    assert told(["a.jpg", "b.jpg", "c.jpg"])[1:] == ({}, [])
    assert len(list(tmp_path.glob("*.json"))) == 1


@on_a_mac
@pytest.mark.parametrize("letter", ["a", "あ", "😀"])
def test_photos_with_the_longest_names_are_used(monkeypatch, tmp_path, letter):
    folder, out = tmp_path / "media", tmp_path / "out"
    folder.mkdir()
    long = letter * (249 // (len(letter.encode("utf-16-le")) // 2))
    names = sorted([f"{long}1.webp", f"{long}2.webp", f"{long}3.jpg"])
    for name in names:
        Image.new("RGB", (30, 20), "red").save(folder / name)
    problems = []
    found, copies = cli.files(folder, out, problems)
    assert found == names and len(set(copies.values())) == 2 and not problems
    answering(lambda schema, prompt, captions: {"items": [described(c) for c in captions]}, monkeypatch, materials)
    items = materials.scan([folder / n for n in names], out / "cache", "m", print, problems, copies)
    assert [i["file"] for i in items] == names and len({i["look"] for i in items}) == 3 and not problems


def test_only_names_that_are_too_long_are_cut():
    assert fitted("IMG_1", "-9.jpg") == "IMG_1-9.jpg"
    one, other = fitted("a" * 260 + "1", ".jpg"), fitted("a" * 260 + "2", ".jpg")
    assert one != other and max(len(one), len(other)) <= 250 and one.endswith(".jpg")


def test_a_video_without_stills_for_the_face_check_does_not_stop_the_others(monkeypatch, tmp_path):
    names = ["broken", "full", "good"]
    for name in names:
        (tmp_path / name).write_text("")

    def sheet(path, times):
        if path.name == "broken":
            raise subprocess.CalledProcessError(1, "ffmpeg")
        if path.name == "full":
            raise OSError("no space left")
        return Image.new("RGB", (4, 4))
    monkeypatch.setattr(materials, "_sheet", sheet)
    asked = answering(lambda schema, prompt, captions: {"items": [{"file": c, "bad": []} for c in captions]}, monkeypatch, materials)
    counted = []
    monkeypatch.setattr(materials.progress, "advance", lambda by=1, cached=None: counted.append(cached))

    def checked(*some):
        problems = []
        items = materials.recheck([scene(n, "meal", faces="others_small") for n in some], tmp_path, tmp_path, "m", problems)
        return {i["file"]: (i["faces"], i["usable"]) for i in items}, problems
    found, problems = checked(*names)
    assert found == {"broken": ("unknown", []), "full": ("unknown", []), "good": ("others_small", [[0, 9]])}
    assert [captions for _, captions in asked] == [["good"]]
    assert len(problems) == 1 and "2個: broken、full" in problems[0]
    assert checked("broken")[0] == {"broken": ("unknown", [])}
    assert len(asked) == 1 and counted == [False]  # nothing to ask, but the step is over


def test_scenes_that_could_not_be_sorted_do_not_count_as_one_kind():
    items = [scene("a", materials.UNKNOWN), scene("b", materials.UNKNOWN), scene("c", "street"), scene("d", "street")]
    proposed = {"c": (None, 0, 0, ""), "a": (None, 1, 0, ""), "d": (None, 2, 0, "")}
    shots = montage.arrange(SLOTS[:3], [], items, proposed, ())
    assert {s[1]["file"] for s in shots} >= {"a", "b"}  # rather than the street twice
