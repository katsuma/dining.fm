"""Run with: uv run --python 3.12 --with pytest --with numpy pytest tests/autocut"""

import json
import subprocess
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
    got = aired.select(words, [[4.9, 8.5], [0.5, 2.5], [2.5, 3.05]], [0, 3.6, 5.6])  # "b" is cut, "a" was moved to the end
    assert [w["text"] for w in got] == ["c", "d", "a"]
    assert got[0]["at"] == pytest.approx(0.1) and got[2]["at"] == pytest.approx(4.1)


def test_a_word_with_a_cut_inside_is_listed_once_and_a_repeated_one_twice():
    words = [word(1, 2, "a")]
    assert len(aired.select(words, [[0, 1.4], [1.6, 3]], [0, 1.4])) == 1
    assert len(aired.select(words, [[0, 3], [0, 3]], [0, 3])) == 2


def test_music_between_two_pieces_moves_the_words_after_it():
    words = [word(1, 2, "a"), word(5, 6, "b")]
    assert [w["at"] for w in aired.select(words, [[0, 3], [4, 7]], [0, 3])] == [pytest.approx(x, abs=0.01) for x in (1, 4)]
    assert [w["at"] for w in aired.select(words, [[0, 3], [4, 7]], [0, 29])] == [pytest.approx(x, abs=0.01) for x in (1, 30)]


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
    assert summary.embedding_text(["A", "B", "dining.fm"], ["C", "A", "C"], ["D"]) == "A B A B A B C D"


def test_embedding_text_keeps_every_name_but_only_a_few_themes():
    names, themes = [f"N{i}" for i in range(50)], [f"T{i}" for i in range(20)]
    assert summary.embedding_text(["A"], names, themes).split() == ["A"] * 3 + names + themes[:summary.THEMES]


def test_words_of_the_show_are_dropped_but_not_names_that_contain_them():
    names = ["ポッドキャスト", "Podcast", "dining.fm", "katsuma", "ポッドキャストウィークエンド"]
    assert summary.embedding_text(["A"], names, []) == "A A A ポッドキャストウィークエンド"


def test_one_failure_does_not_cost_the_other_fields(monkeypatch, tmp_path):
    def ask(prompt, schema, model, cache_dir, read):
        wanted = schema["required"]
        if wanted == ["replacements"]:
            raise RuntimeError("broken")
        return read({"summary": "短い"} if wanted == ["summary"] else {"topics": ["T"]} if wanted == ["topics"]
                    else {"main": ["M"], "names": [], "themes": []})
    monkeypatch.setattr(judge, "ask", ask)
    fields, turns, used, errors = summary.run([turn("本文")], NAMES, "説明", "用語", tmp_path, "m")
    assert fields == {"summary": None, "topics": ["T"], "embedding_text": "M M M"}
    assert turns[0]["text"] == "本文" and used == []
    assert set(errors) == {"summary", "corrections 0-0"}


class Claude:
    """Stands in for `claude -p`; `summaries` and `fixes` are its successive answers to those questions."""

    def __init__(self, monkeypatch, *summaries, fixes=()):
        self.summaries, self.fixes, self.asked = list(summaries), list(fixes), []
        monkeypatch.setattr(subprocess, "run", self.run)

    def run(self, command, **_):
        wanted = json.loads(command[command.index("--json-schema") + 1])["required"]
        self.asked.append(wanted[0])
        answer = {"summary": self.summaries.pop(0)} if wanted == ["summary"] else \
            {"replacements": self.fixes.pop(0) if wanted == ["replacements"] and self.fixes else [],
             "topics": ["T"], "main": ["M"], "names": [], "themes": []}
        return subprocess.CompletedProcess(command, 0, json.dumps({"structured_output": {k: answer[k] for k in wanted}}), "")


def summarise(cache):
    return summary.run([turn("本文")], NAMES, "説明", "用語", cache, "m")


def test_a_second_attempt_clears_the_error(monkeypatch, tmp_path):
    Claude(monkeypatch, "短い", "あ" * 500)
    fields, _, _, errors = summarise(tmp_path)
    assert len(fields["summary"]) == 500 and errors == {}


def test_unusable_answers_are_asked_for_again_on_the_next_run(monkeypatch, tmp_path):
    claude = Claude(monkeypatch, "短い", "短い", "あ" * 500)
    fields, _, _, errors = summarise(tmp_path)
    assert fields["summary"] is None and set(errors) == {"summary"}
    claude.asked.clear()
    fields, _, _, errors = summarise(tmp_path)
    assert len(fields["summary"]) == 500 and errors == {}
    assert claude.asked == ["summary"]  # the other fields came from the cache
    claude.asked.clear()
    summarise(tmp_path)
    assert claude.asked == []


def test_an_unusable_answer_cached_earlier_is_replaced(monkeypatch, tmp_path):
    claude = Claude(monkeypatch, "あ" * 500, "い" * 500)
    summarise(tmp_path)
    for path in tmp_path.glob("*.json"):
        if "summary" in json.loads(path.read_text()):
            path.write_text(json.dumps({"summary": "短い"}))
    claude.asked.clear()
    assert summarise(tmp_path)[0]["summary"] == "い" * 500 and claude.asked == ["summary"]


def test_ask_without_a_check_returns_and_caches_any_answer(monkeypatch, tmp_path):
    claude = Claude(monkeypatch, "短い")
    ask = lambda: judge.ask("p", {"required": ["summary"]}, "m", tmp_path)
    assert ask() == ask() == {"summary": "短い"} and len(claude.asked) == 1


def replacement(a, b, line=0):
    return {"line": line, "from": a, "to": b}


def test_corrections_that_all_miss_are_reported_and_asked_for_again(monkeypatch, tmp_path):
    miss, far, fit = replacement("ない", "x"), replacement("本文", "x", line=5), replacement("本文", "訂正")
    claude = Claude(monkeypatch, "あ" * 500, "い" * 500, fixes=[[miss], [far], [miss, fit]])
    _, turns, used, errors = summarise(tmp_path)
    assert turns[0]["text"] == "本文" and used == [] and set(errors) == {"corrections 0-0"}
    claude.asked.clear()
    _, turns, used, errors = summarise(tmp_path)  # one that misses does not cost the one that fits
    assert turns[0]["text"] == "訂正" and used == [fit] and errors == {}
    claude.asked.clear()
    assert summarise(tmp_path)[2] == [fit] and claude.asked == []


@pytest.mark.parametrize("nothing", [[], [replacement("本文", "本文")]])
def test_nothing_to_correct_is_a_valid_answer(monkeypatch, tmp_path, nothing):
    claude = Claude(monkeypatch, "あ" * 500, fixes=[nothing])
    assert summarise(tmp_path)[3] == {} and claude.asked.count("replacements") == 1
