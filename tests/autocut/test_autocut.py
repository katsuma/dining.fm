"""Run with: uv run --python 3.12 --with pytest --with numpy pytest tests/autocut"""

import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))

from autocut import evaluate, fcpxml, plan, units  # noqa: E402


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
    assert 2 - (got[0]["end"] - got[0]["start"]) == pytest.approx(plan.PAUSE_KEEP)
    assert got[0]["start"] > 2 and got[0]["end"] < 4


def test_removed_unit_leaves_neighbours_whole():
    speech = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    got = plan.plan(speech, [{"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": "high"}])
    assert len(got) == 1 and got[0]["kind"] == "filler"
    assert 2 <= got[0]["start"] < 2.3 and 2.7 < got[0]["end"] <= 3


def test_doubtful_removals_are_dropped():
    apart = units.split(levels((1, 2), (2.3, 2.7), (3, 4)), [[], []], [])
    brief = units.split(levels((1, 2), (2.1, 2.3), (2.4, 4)), [[], []], [])
    decision = {"from": 1, "to": 1, "kind": "filler", "reason": "x", "confidence": "high"}
    assert plan.plan(brief, [decision]) == []
    apart[1]["both"] = True
    assert plan.plan(apart, [decision]) == []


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
