"""Run with: uv run --python 3.12 --with pytest --with numpy --with pillow pytest tests/talking"""

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))
sys.dont_write_bytecode = True

from talking import drift, film, lips, mouths, voice  # noqa: E402

FPS = 30
ENTRY = {"line": 4, "inner_line": 3, "half": 0.7, "skin": [255, 255, 255], "inside": [255, 0, 0], "mouths": [
    {"upper": [[x, 50], [x + 10, 51], [x + 20, 50]], "lower": [[x, 50], [x + 10, 60], [x + 20, 50]], "smile": 3}
    for x in (40, 140)]}


def art():
    picture = np.full((108, 192, 3), 255, np.uint8)
    picture[90:] = (250, 250, 200)
    picture[30:34, 45:55] = 0  # a nose
    for m in ENTRY["mouths"]:
        x, y = m["upper"][0]
        picture[y - 2:y + 12, x:x + 20] = 0
    return picture


def shapes(level, other=None):
    level = np.asarray(level, float)
    other = np.full(len(level), -60.0) if other is None else np.asarray(other, float)
    return lips.shapes(level, other, FPS, len(level) * FPS // 100)


def spells(shown):
    edges = np.r_[0, np.flatnonzero(np.diff(shown)) + 1, len(shown)]
    return [(shown[a], b - a) for a, b in zip(edges, edges[1:])]


def test_raw_levels_move_to_episode_time_around_music():
    raw = np.tile(np.arange(1000.0), (2, 1))
    out = voice.aired(raw, [[1.0, 2.0], [5.0, 6.0]], [0.0, 3.0], 0.0, 4.0)
    assert (out[0, 50], out[0, 200], out[0, 350]) == (150, voice.NOTHING, 550)
    assert voice.aired(raw, [[5.0, 6.0]], [3.0], 3.2, 3.8)[1, 0] == 520


def test_bleed_is_not_speech_but_talking_at_once_is():
    loud, bleed = np.zeros(200), np.full(200, -20.0)
    assert not voice.speaking(bleed, loud).any()
    assert voice.speaking(loud - 8, loud).all()


def test_whoever_is_silent_keeps_the_mouth_of_the_illustration():
    assert set(shapes(np.full(500, -60.0))) == {lips.OPEN}
    assert set(shapes(np.full(500, -25.0), np.zeros(500))) == {lips.OPEN}


@pytest.mark.parametrize("level", [
    np.zeros(1000), np.where(np.arange(1000) // 10 % 2, 0.0, -20.0), np.where(np.arange(1000) // 3 % 2, 0.0, -20.0)])
def test_while_speaking_the_mouth_neither_flickers_nor_stops(level):
    found = spells(shapes(level))[1:-1]
    assert len(found) > 10
    assert min(n for _, n in found) >= 4
    assert max(n for s, n in found if s != lips.OPEN) <= 8
    assert max(n for s, n in found if s == lips.OPEN) <= 14


def test_a_short_remark_moves_the_mouth_on_time_and_leaves_it_as_it_was():
    level = np.full(400, -60.0)
    level[200:220] = 0.0
    shown = shapes(level)
    moved = np.flatnonzero(shown != lips.OPEN)
    assert abs(moved[0] / FPS - 2.0) <= 0.1
    assert len(moved) >= 7 and moved[-1] / FPS < 2.5
    assert shown[-1] == lips.OPEN


def test_only_the_mouths_are_drawn_and_the_open_one_is_the_original():
    picture = art()
    drawn = mouths.drawings(picture, ENTRY)
    assert (drawn[lips.OPEN, lips.OPEN] == picture).all()
    for (first, second), result in drawn.items():
        changed = (result != picture).any(2)
        assert changed[40:70, 30:70].any() == (first != lips.OPEN)
        assert changed[40:70, 130:170].any() == (second != lips.OPEN)
        changed[40:70, 30:70] = changed[40:70, 130:170] = False
        assert not changed.any()
    closed, half = (drawn[s, lips.OPEN][40:70, 30:70].astype(int) for s in (lips.CLOSED, lips.HALF))
    red = lambda spot: (spot[..., 0] - spot[..., 1] > 150).any()
    assert red(half) and not red(closed)


def test_an_illustration_is_known_by_its_pixels(monkeypatch, tmp_path):
    picture = art()
    known = tmp_path / "mouths.json"
    known.write_text(json.dumps({mouths.fingerprint(picture): ENTRY}))
    monkeypatch.setattr(mouths, "KNOWN", known)
    for name, more in (("a.png", {}), ("b.png", {"compress_level": 0})):
        mouths.Image.fromarray(picture).save(tmp_path / name, **more)
        assert mouths.find(mouths.load(tmp_path / name)) == ENTRY
    picture[0, 0] = 0
    with pytest.raises(mouths.Unknown, match=mouths.fingerprint(picture)):
        mouths.find(picture)


def test_every_known_illustration_has_what_is_needed():
    for entry in json.loads(Path(mouths.KNOWN).read_text()).values():
        assert ENTRY.keys() | {"floating"} == entry.keys() and len(entry["mouths"]) == 2


def scattered():
    """Two loose things, the second right above something that stays, and their pixels."""
    picture = np.full((108, 192, 3), 255, np.uint8)
    picture[90:] = 0
    picture[20:26, 20:30] = (0, 128, 0)
    picture[82:87, 100:110] = (200, 0, 0)
    return picture, [[22, 22], [102, 84]]


def test_loose_things_float_apart_and_touch_nothing():
    picture, seeds = scattered()
    rest, things = drift.lift(picture, seeds)
    assert (rest[:90] == 255).all() and (rest[90:] == picture[90:]).all()
    assert all(4 <= 2 * t["reach"] <= 8 for t in things)
    assert things[0]["middle"] == 0 and things[1]["middle"] < 0  # there is no room below
    lowest = max(drift.height(things[1], n / 30) for n in range(300))
    assert 87 + lowest <= 90 - drift.CLEAR
    assert things[0]["period"] != things[1]["period"]
    assert [t["reach"] for t in drift.lift(picture, seeds)[1]] == [t["reach"] for t in things]
    floating = drift.Floating(things, (192, 108), (384, 216))
    base = np.concatenate([np.round(p).astype(np.uint8).ravel() for p in drift.planes(rest.repeat(2, 0).repeat(2, 1))])
    middles = []
    for n in range(300):
        y = floating.add(base, n / 30)[:384 * 216].reshape(216, 384).astype(float)
        assert (y[180:] == 16).all() and (y[177:180] >= 225).all()
        ink = 235 - y[20:80, 30:70]
        middles.append((ink.sum(1) @ np.arange(60)) / ink.sum())
        assert ink.sum() == pytest.approx(219 * 0.64 * 240, rel=0.03)  # it neither fades nor leaves a trace
    assert 4 <= np.ptp(middles) / 2 <= 8 and 0 < np.abs(np.diff(middles)).max() < 0.6


def test_between_two_things_there_is_only_as_much_movement_as_fits():
    picture, seeds = scattered()
    picture[70:76, 95:115] = 0
    thing = drift.lift(picture, seeds)[1][1]
    assert 2 * thing["reach"] == pytest.approx(82 - 76 + 90 - 87 - 2 * drift.CLEAR)


@pytest.mark.parametrize("top", [0, 2, 50, 96, 104])  # the last one ends at the bottom edge
def test_near_an_edge_a_thing_stays_whole_and_inside(top):
    picture = np.full((108, 192, 3), 255, np.uint8)
    picture[top:top + 4, 0:10] = 0
    rest, (thing,) = drift.lift(picture, [[5, top + 1]])
    lows = [drift.height(thing, n / 30) for n in range(300)]
    assert top + min(lows) >= 0 and top + 4 + max(lows) <= 108
    assert thing["reach"] >= 2  # there is always room on the other side
    floating = drift.Floating([thing], (192, 108), (384, 216))
    base = np.concatenate([np.round(p).astype(np.uint8).ravel() for p in drift.planes(rest.repeat(2, 0).repeat(2, 1))])
    for n in range(0, 300, 7):
        ink = 235.0 - floating.add(base, n / 30)[:384 * 216]
        assert ink.sum() == pytest.approx(219 * 160, rel=0.06)


@pytest.mark.parametrize("seed", [[0, 0], [50, 100], [500, 5]])  # paper, the table, outside
def test_what_cannot_be_told_apart_does_not_float(seed):
    with pytest.raises(drift.Attached):
        drift.lift(scattered()[0], [seed])


TURNS = np.where(np.arange(1000) < 500, 0.0, -28.0)


def judged(levels, unmatched=()):
    found = {"length": 10.0, "pieces": [[0, 10]], "starts": [0], "unmatched": list(unmatched)}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(voice, "levels", lambda paths: np.array(levels))
        return film.judge([], found)


def test_talking_at_once_now_and_then_is_no_reason_to_give_up():
    judged([TURNS, np.where((np.arange(1000) >= 400), 0.0, -28.0)])


@pytest.mark.parametrize("levels, unmatched", [
    ([TURNS, TURNS], []), ([TURNS, TURNS[::-1] * 0.3], []),  # the same sound, and bleed that is only 8 dB lower
    ([np.zeros(1000), np.full(1000, -28.0)], []), ([TURNS, TURNS[::-1]], [[0, 5]])])
def test_it_is_not_guessed_who_speaks(levels, unmatched):
    with pytest.raises(film.Unsure):
        judged(levels, unmatched)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
def test_a_film_is_silent_fits_the_sequence_and_is_used_again(monkeypatch, tmp_path):
    from videocut import timeline
    known, picture = tmp_path / "mouths.json", tmp_path / "art.png"
    known.write_text(json.dumps({mouths.fingerprint(art()): ENTRY}))
    monkeypatch.setattr(mouths, "KNOWN", known)
    mouths.Image.fromarray(art()).save(picture)
    level = np.where(np.arange(300) < 150, 0.0, -60.0)
    monkeypatch.setattr(voice, "levels", lambda paths: np.array([level, level[::-1]]))
    monkeypatch.setattr(film.truth, "recover", lambda *a: {"length": 3.0, "pieces": [[0, 3]], "starts": [0], "unmatched": []})
    sound = tmp_path / "e.mp3"
    sound.write_bytes(b"")
    make = lambda end: film.make(picture, sound, [], None, end, tmp_path, "film")
    out, floats = make(2.51)
    assert not floats
    kinds, length = timeline.probe(out)
    assert set(kinds) == {"video"} and timeline.video_format(kinds["video"]) == (1920, 1080, "60")
    assert 2.51 <= length < 2.6
    before = out.stat().st_mtime_ns
    assert make(2.51) == (out, False) and out.stat().st_mtime_ns == before
    assert make(2.0)[0] != out
    kept = film.VERSION
    monkeypatch.setattr(film, "VERSION", kept + 1)
    assert make(2.51)[0] != out
    monkeypatch.setattr(film, "VERSION", kept)
    for seed, expected in (([48, 31], True), ([0, 0], False)):  # the nose, and nothing
        known.write_text(json.dumps({mouths.fingerprint(art()): ENTRY | {"floating": [seed]}}))
        assert make(0.5)[1] == expected
    known.write_text(json.dumps({mouths.fingerprint(art()): ENTRY | {"floating": [[48, 31]]}}))
    slow = make(0.5)[0]
    monkeypatch.setattr(drift, "RANGE", (1.0, 2.0))
    assert make(0.5)[0] != slow
    assert not list(tmp_path.glob(".talking-*"))
