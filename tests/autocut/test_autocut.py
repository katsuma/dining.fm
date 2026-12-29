"""Run with: uv run --python 3.12 --with pytest --with numpy pytest tests/autocut"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))

from autocut import aired, audio, evaluate, fcpxml, judge, kana, opening, plan, transcript, truth, units  # noqa: E402


def levels(*spans, seconds=10.0, speaker=0):
    """0 dB inside the spans, near silence elsewhere; the other mic hears a -25 dB bleed."""
    mine = np.full(int(seconds * 100), -60.0)
    for a, b in spans:
        mine[round(a * 100):round(b * 100)] = 0.0
    other = np.where(mine == 0, -25.0, -60.0) - 5
    return [mine, other] if speaker == 0 else [other, mine]


def test_units_split_at_pauses_and_ignore_tiny_dips():
    got = units.split(levels((1, 2), (2.03, 3), (4, 5)), [[], []], [])
    assert [(u["start"], u["end"]) for u in got] == [(1, 3), (4, 5)]
    assert got[1]["before"] == pytest.approx(1)


def test_bleed_is_not_attributed_to_the_other_speaker():
    token = [1.2, 1.3, "あ", 0.9]
    got = units.split(levels((1, 2)), [[token], [token]], [])
    assert got[0]["kana"] == ["あ", ""]


def test_pause_is_shortened_not_removed():
    got = plan.plan(units.split(levels((1, 2), (4, 5)), [[], []], []), [])
    assert len(got) == 1 and got[0]["kind"] == "pause"
    assert 2 - (got[0]["end"] - got[0]["start"]) == pytest.approx(plan.STYLES["tight"].pause_keep)
    assert got[0]["start"] > 2 and got[0]["end"] < 4


def test_removed_unit_leaves_neighbours_whole():
    speech = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    got = plan.plan(speech, [{"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": "high"}])
    assert len(got) == 1 and got[0]["kind"] == "filler"
    assert 2 <= got[0]["start"] < 2.3 and 2.7 < got[0]["end"] <= 3


def test_doubtful_removals_are_dropped():
    long = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    for doubt in ({"kind": "extra", "confidence": "high"}, {"kind": "filler", "confidence": "low"}):
        assert plan.plan(long, [{"from": 1, "to": 1, "reason": "x"} | doubt]) == []
    apart = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    brief = units.split(levels((1, 2), (2.1, 2.3), (2.4, 4)), [[], []], [])
    decision = {"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": "high"}
    assert plan.plan(brief, [decision]) == []
    apart[1]["both"] = True
    assert plan.plan(apart, [decision]) == []


def test_removals_that_run_into_a_neighbour_need_certainty_and_a_quiet_seam():
    speech = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    def cut(edge, confidence):
        joined = speech[1] | {"before": 0.0, "edges": [edge, -40.0]}
        decision = {"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": confidence}
        return "filler" in [c["kind"] for c in plan.plan([speech[0], joined, speech[2]], [decision])]
    assert cut(-20.0, "high")
    assert not cut(-10.0, "high")
    assert not cut(-20.0, "medium")


def test_unrecognised_sound_needs_certainty():
    speech = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    def cut(kana, confidence):
        decision = {"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": confidence}
        return "filler" in [c["kind"] for c in plan.plan([speech[0], speech[1] | {"kana": kana}, speech[2]], [decision])]
    assert cut(["", ""], "high") and cut(["え", ""], "medium")
    assert not cut(["", ""], "medium")


def test_gentle_cuts_less():
    speech = units.split(levels((1, 2), (2.45, 3), (4, 5)), [[], []], [])
    tight, gentle = (plan.plan(speech, [], style) for style in ("tight", "gentle"))
    assert (len(tight), len(gentle)) == (2, 1)


def test_sound_check_becomes_the_first_cut():
    speech = units.split(levels((1, 1.2), (3, 3.2), (5, 6), (6.1, 8)), [[], []], [])
    got = plan.plan(speech, [{"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": "high"}], opening=2)
    assert [(c["kind"], c["start"], c["end"]) for c in got] == [("opening", 0.0, 4.9)]
    assert fcpxml.keeps(got, 1000)[0] == (490, 1000)  # the asset still starts at 0, so the edge can be dragged back


def test_opening_answer_is_checked(monkeypatch, tmp_path):
    speech = units.split(levels((1, 2), (3, 4), (5, 6)), [[], []], [])
    reply = lambda **a: monkeypatch.setattr(judge, "ask", lambda *_: {"reason": "x"} | a)
    reply(start=1, topic=2)
    assert opening.find(speech, tmp_path, "m") == (1, 2)
    reply(start=1, topic=0)
    assert opening.find(speech, tmp_path, "m") == (1, 1)
    reply(start=9, topic=9)
    with pytest.raises(RuntimeError):
        opening.find(speech, tmp_path, "m")


def test_opening_error_is_measured_from_the_published_start():
    truth = {"range": [10, 100], "cuts": [{"start": 20.5, "end": 21, "mix": 10, "conf": 0.9, "unmatched": 0}]}
    got = evaluate.compare([{"start": 0, "end": 10.2, "kind": "opening"}], truth, 120)
    assert got["opening_error"] == pytest.approx(-0.3) and got["all"]["cuts"] == 0


def test_fcpxml_regions_are_contiguous_and_tracks_stay_in_sync():
    cuts = [{"start": 1.0, "end": 1.5}, {"start": 3.0, "end": 4.0}]
    xml = fcpxml.render("t", [("a", "/x/a #01.aif"), ("b", "/x/b #01.aif")], 441000 + 7, cuts)
    clips = [tuple(map(int, m)) for m in re.findall(
        r'lane="-(\d)" name="\w" offset="(\d+)/44100s" start="(\d+)/44100s" duration="(\d+)/44100s"', xml)]
    one, two = ([c[1:] for c in clips if c[0] == lane] for lane in (1, 2))
    assert one == two == [(0, 0, 44100), (44100, 66150, 66150), (110250, 176400, 264600)]
    assert "a%20%2301.aif" in xml


def test_overlapping_cuts_do_not_duplicate_audio():
    assert fcpxml.keeps([{"start": 1, "end": 3}, {"start": 2, "end": 4}], 1000) == [(0, 100), (400, 1000)]


def test_evaluation_ignores_theme_cuts_and_unaired_audio():
    cut = lambda a, b: {"start": a, "end": b, "conf": 0.9, "unmatched": 0, "kind": "pause"}
    truth = {"range": [10, 100], "cuts": [cut(20, 21), cut(50, 75)]}
    got = evaluate.compare([cut(5, 6), cut(20.5, 21.5), cut(60, 61)], truth, 120)
    assert got["real_cuts"] == 1 and got["all"]["cuts"] == 1
    assert got["all"]["precision"] == pytest.approx(0.5) == got["all"]["recall"]
    assert got["all"]["precision_tolerant"] == pytest.approx(0.75)


def recording(*spans, seconds=30.0, level=-30.0):
    """Raw level of a mic on which someone talks during the spans."""
    out = np.full(int(seconds * 100), -90.0)
    for a, b in spans:
        out[round(a * 100):round(b * 100)] = level
    return out


def test_bleed_is_recognised_on_the_mic_of_someone_who_hardly_talks():
    one = recording((1, 9), (10, 19), (21, 29))
    two = np.maximum(recording((9.2, 9.8)), np.where(one > -90, one - 25, -90))  # 2% of the time, plus bleed
    token = [2.0, 2.1, "あ", 0.9]
    got = units.split(units.relative_pair([one, two]), [[token], [token, [9.4, 9.5, "い", 0.9]]], [])
    assert [u["kana"] for u in got[:2]] == [["あ", ""], ["", "い"]]


def test_a_dead_microphone_does_not_hide_pauses():
    dead = np.full(3000, -120.0)
    got = units.split(units.relative_pair([recording((1, 9), (10, 19)), dead]), [[], []], [])
    assert [(u["start"], u["end"]) for u in got] == [(1, 9), (10, 19)]
    assert units.split(units.relative_pair([dead, dead]), [[], []], []) == []


def test_levels_of_an_ordinary_pair_are_each_measured_on_their_own():
    pair = [recording((1, 9)), recording((10, 19), level=-37.0)]
    assert [lv.max() for lv in units.relative_pair(pair)] == [0, 0]


def test_silent_tracks_do_not_spoil_the_mix():
    voice, dead, sparse = (np.zeros(1000, np.float32) for _ in range(3))
    voice[::2], sparse[:5] = 0.5, 0.1
    for tracks in ([voice, dead], [dead, voice], [voice, sparse], [dead, dead]):
        mix = transcript.mix(tracks)
        assert np.isfinite(mix).all() and mix.dtype == np.float32
        assert np.abs(mix).max() == (1 if any(t.any() for t in tracks) else 0)


def test_removals_at_either_end_are_cut():
    speech = units.split(levels((1, 1.5), (2, 3), (3.1, 5), (6, 6.5)), [[], []], [])
    drop = lambda k: {"from": k, "to": k, "kind": "filler", "reason": "x", "confidence": "high"}
    got = plan.plan(speech, [drop(0), drop(3)])
    assert [c["kind"] for c in got] == ["filler", "filler"]
    assert got[0]["start"] == 0 and 1.5 < got[0]["end"] <= 2
    assert 5 <= got[1]["start"] < 6 and got[1]["end"] == 10
    assert plan.plan(speech, [drop(k) for k in range(4)]) == []  # never the whole recording


def test_removal_right_after_the_sound_check_joins_it():
    speech = units.split(levels((1, 1.2), (3, 3.5), (4, 6)), [[], []], [])
    got = plan.plan(speech, [{"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": "high"}], opening=1)
    assert [c["kind"] for c in got] == ["opening", "filler"]
    assert got[0]["end"] == got[1]["start"] and 3.5 < got[1]["end"] <= 4
    assert plan.talk_start(got) == got[1]["end"]


@pytest.mark.parametrize("outcome", ["timeout", "garbage"])
def test_a_failed_claude_call_is_a_runtime_error(monkeypatch, tmp_path, outcome):
    def run(*args, **kwargs):
        if outcome == "timeout":
            raise subprocess.TimeoutExpired("claude", 900)
        return subprocess.CompletedProcess(args, 0, stdout="not json", stderr="")
    monkeypatch.setattr(judge.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        judge.ask("prompt", {}, "m", tmp_path)


def published(monkeypatch, one, two, aired, spans=((5, 20), (23, 40))):
    """Align an episode made of these spans (seconds) of `aired`."""
    at = lambda s: int(s * truth.RATE)
    files = {"mix": np.concatenate([aired[at(a):at(b)] for a, b in spans]), "one": one, "two": two}
    monkeypatch.setattr(audio, "load", lambda name, rate: files[name])
    return truth.recover("mix", ("one", "two"))


def noise(seed):
    rng = np.random.default_rng(seed)
    size = 45 * truth.RATE
    return rng.standard_normal(size) * np.repeat(rng.random(size // 1000 + 1), 1000)[:size]


@pytest.mark.parametrize("silent", [None, 0, 1])
def test_alignment_works_with_a_dead_microphone(monkeypatch, silent):
    tracks = [noise(k) * (k != silent) for k in (0, 1)]
    got = published(monkeypatch, *tracks, aired=sum(tracks))
    assert got["range"] == pytest.approx([5, 40], abs=0.1)
    assert [(c["start"], c["end"]) for c in got["cuts"]] == [pytest.approx((20, 23), abs=0.1)]


@pytest.mark.parametrize("short", [0, 1])
def test_nothing_is_lost_when_one_track_ends_earlier(monkeypatch, short):
    tracks = [noise(k) for k in (0, 1)]
    ends = 25 * truth.RATE
    tracks[short][ends:] = 0
    aired_audio = sum(tracks)
    tracks[short] = tracks[short][:ends]
    assert len(transcript.mix(tracks)) == 45 * truth.RATE
    got = published(monkeypatch, *tracks, aired=aired_audio)
    assert got["range"] == pytest.approx([5, 40], abs=0.1) and len(got["cuts"]) == 1


def test_what_is_not_in_the_raw_tracks_is_reported_in_episode_time(monkeypatch):
    tracks = [noise(k) for k in (0, 1)]
    aired_audio = sum(tracks)
    aired_audio[15 * truth.RATE: 20 * truth.RATE] = noise(7)[:5 * truth.RATE]
    got = published(monkeypatch, *tracks, aired=aired_audio)
    assert got["unmatched"] == [pytest.approx([10, 15], abs=0.3)]


@pytest.mark.parametrize("before, after", [((5, 20), (23, 40)), ((5, 20), (19, 40)), ((5, 20), (20, 40))])
def test_pieces_after_inserted_music_start_where_they_are_heard(monkeypatch, before, after):
    """The talk may go on after the theme with a cut, a little repeated, or exactly where it stopped."""
    tracks, at = [noise(k) for k in (0, 1)], lambda s: int(s * truth.RATE)
    talk, music = sum(tracks), noise(7)[:at(10)]
    files = {"mix": np.concatenate([talk[at(before[0]):at(before[1])], music, talk[at(after[0]):at(after[1])]]),
             "one": tracks[0], "two": tracks[1]}
    monkeypatch.setattr(audio, "load", lambda name, rate: files[name])
    got = truth.recover("mix", ("one", "two"))
    assert got["starts"][0] == pytest.approx(0, abs=0.1) and got["starts"][-1] == pytest.approx(25, abs=0.3)
    words = [{"start": s + 0.2, "end": s + 0.8, "text": str(s)} for s in range(45)]
    late = {w["text"]: w["at"] for w in aired.select(words, got["pieces"], got["starts"])}
    assert late["10"] == pytest.approx(5.2, abs=0.2) and late["30"] == pytest.approx(25.2 + 30 - after[0], abs=0.2)


def test_material_moved_too_far_back_is_reported(monkeypatch):
    """A known limit of the alignment: the words are lost, but not silently."""
    tracks = [np.concatenate([noise(k), noise(k + 10), noise(k + 20), noise(k + 30)]) for k in (0, 1)]
    got = published(monkeypatch, *tracks, aired=sum(tracks), spans=[(40, 150), (5, 35)])
    assert got["unmatched"] == [pytest.approx([110, 140], abs=0.5)]
    assert aired.missing([*got["unmatched"], [150, 160]], 400)  # not taken for the theme or the closing music


THEME, END = [64.7, 91.0], [2551.3, 2558.2]


@pytest.mark.parametrize("unmatched, expected", [
    ([THEME, [900, 903.4], END], []),                            # an ordinary episode
    ([THEME, [900, 912], END], [[900, 912]]),
    ([[60, 100], END], [[60, 100]]),                             # too long for the theme
    ([THEME, [2500, 2560]], [[2500, 2560]]),                     # too long for the closing music
    ([THEME, [2000, 2026], END], [[2000, 2026]])])               # as long as the theme, but another one
def test_only_unusual_gaps_are_reported(unmatched, expected):
    assert aired.missing(unmatched, 2560) == expected


def test_many_short_gaps_are_reported_together():
    short = [[t, t + 4.0] for t in range(100, 2500, 50)]
    assert aired.missing(short, 2560) == short


@pytest.mark.parametrize("spans", [
    [(5, 20), (23, 40)],             # a cut
    [(24, 40), (5, 20)],             # reordered
    [(5, 20), (10, 25), (28, 40)]])  # 10-20s is heard twice
def test_alignment_recovers_what_was_aired_in_the_order_of_the_episode(monkeypatch, spans):
    tracks = [noise(k) for k in (0, 1)]
    got = published(monkeypatch, *tracks, aired=sum(tracks), spans=spans)
    pieces = got["pieces"]
    assert pieces == [pytest.approx(span, abs=0.1) for span in spans]
    words = [{"start": s + 0.2, "end": s + 0.8, "text": str(s)} for s in range(45)]
    lengths = [b - a for a, b in spans]
    assert got["starts"] == pytest.approx([sum(lengths[:k]) for k in range(len(spans))], abs=0.1)
    assert [w["text"] for w in aired.select(words, pieces, got["starts"])] == [str(s) for a, b in spans for s in range(a, b)]


def test_alignment_says_so_when_nothing_matches(monkeypatch):
    dead = np.zeros(45 * truth.RATE)
    with pytest.raises(RuntimeError):
        published(monkeypatch, dead, dead, aired=noise(0))
    with pytest.raises(RuntimeError):
        published(monkeypatch, noise(1), noise(2), aired=noise(3))


@pytest.mark.parametrize("read", [
    lambda paths, cache: transcript.transcribe(paths[1:], cache),
    lambda paths, cache: kana.transcribe(paths[1:], cache),
    lambda paths, cache: truth.recover(paths[0], paths[1:], cache)])
def test_caches_are_not_used_after_the_audio_changed(monkeypatch, tmp_path, read):
    class Redone(Exception):
        pass
    def redo(*_, **__):
        raise Redone
    monkeypatch.setattr(audio, "load", redo)
    for name in ("mlx_whisper", "torch", "transformers", "huggingface_hub"):  # not needed for this
        monkeypatch.setitem(sys.modules, name, MagicMock())
    (tmp_path / "vocab.json").write_text("{}")
    sys.modules["huggingface_hub"].hf_hub_download.return_value = tmp_path / "vocab.json"
    paths, cache = [tmp_path / n for n in ("mix.mp3", "one.aif", "two.aif")], tmp_path / "cache.json"
    for p in paths:
        p.write_text("")
        os.utime(p, (1000, 1000))
    kept = {"starts": [1]}
    cache.write_text(json.dumps(kept))
    os.utime(cache, (2000, 2000))
    assert read(paths, cache) == kept
    os.utime(paths[2], (3000, 3000))
    with pytest.raises(Redone):
        read(paths, cache)


def test_an_alignment_cached_without_the_start_of_the_pieces_is_done_again(monkeypatch, tmp_path):
    monkeypatch.setattr(audio, "load", MagicMock(side_effect=InterruptedError))
    paths, cache = [tmp_path / n for n in ("mix.mp3", "one.aif", "two.aif")], tmp_path / "cache.json"
    for p in paths:
        p.write_text("")
        os.utime(p, (1000, 1000))
    cache.write_text('{"pieces": []}')
    with pytest.raises(InterruptedError):
        truth.recover(paths[0], paths[1:], cache)
