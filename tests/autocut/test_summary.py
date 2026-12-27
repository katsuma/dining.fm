"""Run with: uv run --python 3.12 --with pytest --with numpy pytest tests/autocut"""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "lib"))

from autocut import aired, judge, summary  # noqa: E402

NAMES = ("katsuma", "daikoku")


def word(start, end, text):
    return {"start": start, "end": end, "text": text}


def turn(text, who=0):
    return {"who": who, "at": 0.0, "text": text}


def test_only_aired_words_are_kept_in_the_order_of_the_episode():
    words = [word(1, 2, "a"), word(3, 4, "b"), word(5, 6, "c"), word(7, 8, "d")]
    got = aired.select(words, [[4.9, 8.5], [0.5, 2.5], [2.5, 3.05]])  # "b" is cut, "a" was moved to the end
    assert [w["text"] for w in got] == ["c", "d", "a"]
    assert got[0]["at"] == pytest.approx(0.1) and got[2]["at"] == pytest.approx(4.1)


def test_a_word_with_a_cut_inside_is_listed_once_and_a_repeated_one_twice():
    words = [word(1, 2, "a")]
    assert len(aired.select(words, [[0, 1.4], [1.6, 3]])) == 1
    assert len(aired.select(words, [[0, 3], [0, 3]])) == 2


def test_speaker_is_the_louder_microphone():
    a, b = np.full(400, -60.0), np.full(400, -60.0)
    a[:200], b[:200] = 0, -15
    a[200:], b[200:] = -15, 0
    a[90:100], b[90:100] = -2, 0  # a moment of doubt does not change the speaker
    words = [w | {"seg": w["start"] >= 2} for w in (
        word(0, .9, "x"), word(.9, 1, "y"), word(1, 2, "z。"), word(2, 3, "p"), word(3, 4, "q"))]
    who = aired.speakers(words, [a, b])
    assert who == [0, 0, 0, 1, 1]
    assert [(t["who"], t["text"]) for t in aired.turns([w | {"at": 0} for w in words], who)] == [(0, "xyz。"), (1, "pq")]


def test_only_unmistakable_fillers_are_removed():
    assert aired.tidy("えーと、あのー、あの店はまあまあ、えー、いいですね。") == "あの店はまあまあ、いいですね。"
    assert aired.tidy("ええ、そうです") == "ええ、そうです"


def test_replacements_apply_only_where_they_fit():
    turns = [turn("カラーのカラーはいい"), turn("カラーは好き")]
    fix = lambda line, a, b: {"line": line, "from": a, "to": b}
    got, used = summary.apply(turns, [
        fix(0, "カラー", "kolor"), fix(0, "kolor", "x"), fix(1, "ない", "x"), fix(7, "カラー", "x"),
        fix(1, "", "x"), fix(1, "好き", "好き" * 100)])
    assert [t["text"] for t in got] == ["kolorのkolorはいい", "カラーは好き"]
    assert used == [fix(0, "カラー", "kolor")]
    assert turns[0]["text"] == "カラーのカラーはいい"


def test_chunks_cover_every_line_once():
    spans = summary.chunks([turn("あ" * 900)] * 20)
    assert [i for a, b in spans for i in range(a, b)] == list(range(20)) and len(spans) > 1


def test_embedding_text_repeats_the_main_theme():
    assert summary.embedding_text(["A", "B", "dining.fm"], ["C", "A", "C"]) == "A B A B A B C"


def test_one_failure_does_not_cost_the_other_fields(monkeypatch, tmp_path):
    def ask(prompt, schema, model, cache_dir):
        wanted = schema["required"]
        if wanted == ["replacements"]:
            raise RuntimeError("broken")
        return {"summary": "短い"} if wanted == ["summary"] else {"topics": ["T"]} if wanted == ["topics"] \
            else {"main": ["M"], "sub": []}
    monkeypatch.setattr(judge, "ask", ask)
    fields, turns, used, errors = summary.run([turn("本文")], NAMES, "説明", "用語", tmp_path, "m")
    assert fields == {"summary": None, "topics": ["T"], "embedding_text": "M M M"}
    assert turns[0]["text"] == "本文" and used == []
    assert set(errors) == {"summary", "corrections 0-0"}


def test_a_second_attempt_clears_the_error(monkeypatch, tmp_path):
    calls = []
    def ask(prompt, schema, *_):
        calls.append(prompt)
        if schema["required"] == ["summary"]:
            return {"summary": "あ" * (500 if sum(p.rstrip() == prompt.rstrip() for p in calls) > 1 else 5)}
        return {"replacements": [], "topics": ["T"], "main": ["M"], "sub": []}
    monkeypatch.setattr(judge, "ask", ask)
    fields, _, _, errors = summary.run([turn("本文")], NAMES, "説明", "用語", tmp_path, "m")
    assert len(fields["summary"]) == 500 and errors == {}
