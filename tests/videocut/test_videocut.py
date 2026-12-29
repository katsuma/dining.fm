"""Run with: uv run --python 3.12 --with pytest --with numpy --with pillow pytest tests/videocut"""

import importlib.util
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS / "lib"))
sys.dont_write_bytecode = True

from videocut import compare, materials, montage, place, preview, spec, theme, timeline  # noqa: E402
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
    a, b, c = materials.recheck(items, tmp_path, tmp_path, "m")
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
    monkeypatch.setattr(timeline, "image_size", lambda p: (4000, 3000))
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
    monkeypatch.setattr(timeline, "image_size", lambda p: (1600, 900))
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
    monkeypatch.setattr(timeline, "image_size", lambda p: (1600, 900))
    placement = {"end": 2.0, "chapters": [], "captions": [],
                 "media": [{"start": 0, "end": 2, "file": "a.mp4", "src": 0}]}
    root = ET.fromstring(re.sub("<!DOCTYPE.*?>", "", timeline.render("N", placement, "e.mp3", "bg.png", tmp_path)))
    asset = next(a for a in root.iter("asset") if a.get("name") == "a")
    assert Fraction(asset.get("duration").rstrip("s")) == Fraction(60 * 1001, 30000)


def test_a_film_takes_the_place_of_the_still_background(monkeypatch, tmp_path):
    sound = {"codec_type": "audio", "channels": 2, "sample_rate": "48000"}
    monkeypatch.setattr(timeline, "probe", lambda p: (
        {"audio": sound} if Path(p).suffix == ".mp3" else {"video": stream(rate="60/1", nb_frames="3600")}, 60.0))
    monkeypatch.setattr(timeline, "image_size", lambda p: (1280, 720))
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
