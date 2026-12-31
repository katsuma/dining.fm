"""Run with: uv run --python 3.12 --with pytest --with numpy --with pillow pytest tests/progress"""

import json
import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))

import progress  # noqa: E402
from autocut import judge, summary, transcript  # noqa: E402
from videocut import place  # noqa: E402


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "state"))
    monkeypatch.delenv(progress.RESUME, raising=False)
    return tmp_path / "state"


def state(folder):
    path, = folder.glob("*.json")
    return json.loads(path.read_text())


def test_steps_are_shown_and_written_down(folder, capfd):
    with progress.run("autocut", "7", ["one", "two", "three"]):
        with progress.step("one"):
            progress.expect(4, unit="問")
            progress.advance(3)
            progress.current.save()
            now = state(folder)
            assert (now["script"], now["episode"], now["pid"], now["state"]) == ("autocut", "7", os.getpid(), "running")
            assert now["step"]["number"] == 1 and now["step"]["total"] == 3 and now["step"]["name"] == "one"
            assert now["progress"]["done"] == 3 and now["progress"]["total"] == 4
            assert "[1/3] one | 75% (3/4問)" in progress.describe(progress.load()[0])
        with progress.step("three"):  # a step may turn out not to be needed
            progress.cached()
    after = state(folder)
    assert after["state"] == "done" and after["finished"] and after["reason"] is None
    assert [(t["name"], t["cached"]) for t in after["times"]] == [("one", False), ("three", True)]
    out, err = capfd.readouterr()
    assert out == ""
    lines = err.splitlines()
    assert lines[0] == "[1/3] one" and re.fullmatch(r"\[1/3\] one: [\d.]+秒", lines[1])
    assert lines[2] == "[3/3] three" and lines[3].endswith("キャッシュを使用") and lines[4].startswith("完了")
    assert len(lines) == 5 and "\r" not in err
    assert not list(folder.glob("*.tmp"))


def test_nothing_happens_outside_of_a_run(folder, capfd):
    with progress.step("one"):
        progress.expect(2)
        progress.advance()
        progress.at(2)
        progress.cached()
    assert not folder.exists() and capfd.readouterr() == ("", "")


def test_a_share_is_only_given_where_one_is_measured():
    part = {"done": 90, "total": 3600, "unit": progress.CLOCK, "what": None}
    assert progress.measured(part) == "2% (1:30/1:00:00)"
    assert progress.measured(part | {"total": None, "what": "計算"}) == "計算"
    assert progress.measured(part | {"done": 0, "total": 1, "unit": "問"}) == ""
    assert progress.measured(part | {"done": 1.5, "total": 2, "unit": progress.SHARE}) == "75%"


def test_a_terminal_line_is_overwritten_and_fits(folder, monkeypatch):
    written = []
    monkeypatch.setattr(sys, "stderr", SimpleNamespace(isatty=lambda: True, write=written.append, flush=lambda: None))
    monkeypatch.setattr(progress.shutil, "get_terminal_size", lambda: os.terminal_size((20, 5)))
    monkeypatch.setattr(progress, "DRAW", 0)
    with progress.run("autocut", "7", ["とても長い名前の工程です"]):
        with progress.step("とても長い名前の工程です"):
            progress.expect(100, unit="問")
            progress.advance(50)
            progress.log("message")
    shown = [w for w in written if w.startswith("\r") and w != "\r\x1b[K"]
    assert len(shown) >= 3 and shown[0] == "\r[1/1] とても長い名\x1b[K"
    assert written[written.index("message") - 1] == "\r\x1b[K"


def test_a_log_gets_few_lines(folder, capfd, monkeypatch):
    with progress.run("autocut", "7", ["one"]), progress.step("one"):
        progress.expect(1000, unit="問")
        for _ in range(500):
            progress.advance()
        monkeypatch.setattr(progress, "LINE", 0)
        progress.advance()
    lines = capfd.readouterr().err.splitlines()
    assert len(lines) == 4 and lines[1].startswith("[1/1] one 50% (501/1000問)")


def test_answers_from_the_cache_are_told_apart(folder, tmp_path, monkeypatch, capfd):
    reply = SimpleNamespace(returncode=0, stdout=json.dumps({"structured_output": {"n": 1}}), stderr="")
    monkeypatch.setattr(judge.subprocess, "run", lambda *a, **k: reply)
    with progress.run("autocut", "7", ["first", "again", "partly"]):
        for name, questions in (("first", "ab"), ("again", "ab"), ("partly", "abc")):
            with progress.step(name):
                progress.expect(len(questions), unit="問")
                with ThreadPoolExecutor(3) as pool:
                    list(pool.map(lambda q: judge.ask(q, {}, "m", tmp_path), questions))
                assert progress.current.state["progress"]["done"] == len(questions)
    ends = capfd.readouterr().err.splitlines()[1::2]
    assert "キャッシュ" not in ends[0]
    assert ends[1].endswith("キャッシュを使用") and ends[2].endswith("3問中2問はキャッシュ")


def test_a_question_that_fails_is_not_taken_for_cached(folder, tmp_path, monkeypatch):
    def summary_ask(prompt, schema, model, cache, read):
        if "topics" in schema["properties"]:
            raise RuntimeError
        progress.advance(cached=True)
        return []

    def place_ask(prompt, schema, *_):
        if "media" in schema["properties"]:
            raise RuntimeError
        progress.advance(cached=True)
        return {"captions": []}
    monkeypatch.setattr(summary.judge, "ask", summary_ask)
    monkeypatch.setattr(place, "ask", place_ask)
    speech = SimpleNamespace(lines=[{"start": 0, "end": 5, "text": "あ"}], end=10)
    item = {"file": "a.jpg", "faces": "none", "kind": "view", "video": False, "what": "", "mood": "", "place": "", "usable": []}
    with progress.run("autocut", "7", ["summary", "place"]):
        with progress.step("summary"):
            summary.run([{"who": 0, "text": "あ"}], ("a", "b"), "", "", tmp_path, "m")
        with progress.step("place"):
            place.suggest(speech, [item], {"media": [], "theme": [], "captions": []}, "", None, "m", tmp_path, [])
    assert [t["cached"] for t in state(folder)["times"]] == [False, False]


def test_failures_do_not_quote_the_conversation_or_settings(folder, monkeypatch, tmp_path):
    monkeypatch.setenv("SOME_DIR", str(tmp_path / "private"))
    said = "ここだけの話"

    def reason(error):
        for old in folder.glob("*.json"):
            old.unlink()
        with pytest.raises(type(error)):
            with progress.run("autocut", "7", ["one"]), progress.step("one"):
                raise error
        now = state(folder)
        assert now["state"] == "failed" and said not in json.dumps(now, ensure_ascii=False)
        return now["reason"]
    assert reason(ValueError(said)).startswith("ValueError (test_progress.py:")
    assert reason(progress.Failure("claude -p failed", said)) == "claude -p failed"
    assert reason(SystemExit(f"{tmp_path / 'private'}/7.mp3 does not exist")) == "$SOME_DIR/7.mp3 does not exist"
    monkeypatch.setenv("LOGNAME", "katsuma")
    monkeypatch.setenv("USER", "katsuma")
    assert reason(SystemExit("No raw tracks 'katsuma #NN.aif'")) == "No raw tracks 'katsuma #NN.aif'"
    assert reason(SystemExit(3)) == "終了コード 3"
    assert str(progress.Failure("claude -p failed", said)) == f"claude -p failed: {said}"


def test_a_caught_error_does_not_fail_the_run(folder, capfd):
    with progress.run("autocut", "7", ["one", "two"]):
        with pytest.raises(ValueError), progress.step("one"):
            raise ValueError
        with progress.step("two"):
            pass
    assert state(folder)["state"] == "done"
    assert "[1/2] one: 失敗" in capfd.readouterr().err


WAITING = f"""
import signal, sys, time
signal.signal(signal.SIGINT, signal.default_int_handler)  # it is ignored below a shell's "&"
sys.path.insert(0, {str(ROOT / "scripts" / "lib")!r})
import progress
with progress.run("autocut", "7", ["one"]), progress.step("one"):
    print("ready", flush=True)
    time.sleep(60)
"""


@pytest.mark.parametrize("number, kept, shown", [
    (signal.SIGINT, "interrupted", "中断"), (signal.SIGTERM, "interrupted", "中断"),
    (signal.SIGHUP, "interrupted", "中断"), (signal.SIGKILL, "running", "停止")])
def test_a_stopped_run_can_be_told(folder, number, kept, shown):
    with subprocess.Popen([sys.executable, "-c", WAITING], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        process.stdout.readline()
        assert "実行中" in progress.describe(progress.load()[0])
        process.send_signal(number)
        assert process.wait(10) == -number  # it ends as it would without all this
    assert state(folder)["state"] == kept
    assert shown in progress.describe(progress.load()[0])


def test_a_live_process_that_does_not_report_is_not_called_running(folder):
    with progress.run("autocut", "7", ["one"]):
        look = lambda seconds: progress.load(progress.now() + timedelta(seconds=seconds))[0]["state"]
        assert [look(s) for s in (0, 100, 5000)] == ["running", "silent", "stopped"]


def test_the_file_is_updated_while_nothing_moves(folder, monkeypatch):
    monkeypatch.setattr(progress, "BEAT", 0.1)
    with progress.run("autocut", "7", ["one"]) as run, progress.step("one"):
        before = run.saved
        time.sleep(1.5)
        assert run.saved > before


def test_a_folder_that_cannot_be_written_does_not_stop_the_work(tmp_path, monkeypatch, capfd):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("PROGRESS_DIR", str(tmp_path / "file"))
    with progress.run("autocut", "7", ["one"]), progress.step("one"):
        pass
    assert capfd.readouterr().err.count("WARNING") == 1


@pytest.mark.parametrize("resumed", [False, True])
def test_old_runs_are_forgotten(folder, monkeypatch, resumed):
    folder.mkdir()
    if resumed:
        (folder / "mine.json").write_text('{"pid": 1, "steps": []}')
        monkeypatch.setenv(progress.RESUME, str(folder / "mine.json"))
    for name, age in (("old.json", 40), ("new.json", 1), ("other.txt", 40)):
        (folder / name).write_text("{}")
        os.utime(folder / name, (time.time() - age * 86400,) * 2)
    with progress.run("autocut", "7"):
        assert {p.name for p in folder.iterdir()} >= {"new.json", "other.txt"} and not (folder / "old.json").exists()


def test_whisper_is_followed_and_gets_its_progress_bar_back(folder, tmp_path, monkeypatch):
    package, module, seen = ModuleType("mlx_whisper"), ModuleType("mlx_whisper.transcribe"), []
    module.tqdm = theirs = object()

    def work(sound, **_):
        with module.tqdm.tqdm(total=6000, unit="frames", disable=True) as bar:
            bar.update(3000)
            seen.append(dict(progress.current.state["progress"]))
        return {"segments": [{"words": [{"start": 0, "end": 1, "word": "あ", "probability": 1}]}]}
    package.transcribe = work
    monkeypatch.setitem(sys.modules, "mlx_whisper", package)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", module)
    monkeypatch.setattr(transcript.audio, "load", lambda *_: np.ones(10, np.float32))
    with progress.run("autocut", "7", ["one"]), progress.step("one"):
        assert transcript.transcribe(["a", "b"], tmp_path / "words.json")[0]["text"] == "あ"
    assert progress.measured(seen[0]) == "50% (0:30/1:00)" and module.tqdm is theirs


def test_the_command_shows_the_runs(folder):
    with progress.run("autocut", "7", ["one"]), progress.step("one"):
        pass
    command = lambda *args: subprocess.run([sys.executable, ROOT / "scripts" / "progress", *args],
                                           check=True, capture_output=True, text=True).stdout
    assert command().startswith("autocut 7: 完了")
    assert "ありません" in command("8")
    assert json.loads(command("7", "--json"))[0]["state"] == "done"


def test_the_run_that_ended_last_comes_first(folder):
    folder.mkdir()
    at = lambda minutes: progress.stamp(progress.now() - timedelta(minutes=minutes))
    for n, (name, start, end) in enumerate([("long", 60, 1), ("short", 50, 40), ("shorter", 30, 20)]):
        (folder / f"{n}.json").write_text(json.dumps({
            "script": name, "episode": "7", "pid": 1, "state": "done", "reason": None, "started": at(start),
            "updated": at(end), "finished": at(end), "step": None, "progress": None}))
    out = subprocess.run([sys.executable, ROOT / "scripts" / "progress", "--last", "2"], check=True, capture_output=True, text=True).stdout
    assert [line.split()[0] for line in out.splitlines()] == ["long", "shorter"]


def test_ruby_updates_the_file_while_nothing_moves_but_not_while_another_process_has_it(folder):
    code = f"""
require {str(ROOT / "scripts" / "lib" / "progress.rb")!r}
Progress.send(:remove_const, :BEAT)
Progress::BEAT = 0.05
Progress.run('rebuild-summary', 7, %w[first]) do |progress|
  file = Dir["#{{Progress.folder}}/*.json"].first
  seen = -> {{ before = File.stat(file).ino; sleep 0.5; File.stat(file).ino != before }}
  puts progress.step('first') {{ seen.call }}, progress.hand_over {{ seen.call }}, seen.call
end
"""
    done = subprocess.run(["ruby", "-e", code], capture_output=True, text=True)
    assert done.stdout.split() == ["true", "false", "true"], done.stderr


RUBY = f"""
require {str(ROOT / "scripts" / "lib" / "progress.rb")!r}
Progress.run('rebuild-summary', 7, %w[first middle last]) do |progress|
  progress.step('first') {{ }}
  progress.hand_over {{ |env| system(env, *ARGV) }}
  progress.reason = 'the other one stopped'
  exit 1 unless $?.success?
  progress.step('last') {{ raise 'secret' if ENV['BREAK'] }}
end
"""
MIDDLE = f"""
import os, sys
sys.path.insert(0, {str(ROOT / "scripts" / "lib")!r})
import progress
with progress.run("rebuild-summary", "7", ["middle"]), progress.step("middle"):
    print(progress.load()[0]["pid"] == os.getpid(), flush=True)
    if sys.argv[1] == "fail": raise progress.Failure("why", "secret")
    if sys.argv[1] == "kill": os.kill(os.getpid(), 9)
"""


@pytest.mark.parametrize("how, broken, kept, why, times", [
    ("work", {}, "done", None, ["first", "middle", "last"]),
    ("work", {"BREAK": "1"}, "failed", "RuntimeError。", ["first", "middle", "last"]),
    ("fail", {}, "failed", "why", ["first", "middle"]),
    ("kill", {}, "failed", "the other one stopped", ["first"])])
def test_a_run_goes_on_in_another_process_and_back(folder, how, broken, kept, why, times):
    done = subprocess.run(["ruby", "-e", RUBY, sys.executable, "-c", MIDDLE, how], env=os.environ | broken,
                          capture_output=True, text=True)
    now = state(folder)
    assert (done.returncode == 0) == (kept == "done") and "True" in done.stdout
    assert now["state"] == kept and (now["reason"] or "").startswith(why or "")
    assert now["steps"] == ["first", "middle", "last"] and [t["name"] for t in now["times"]] == times
    assert "secret" not in json.dumps(now) and "[2/3] middle" in done.stderr


def test_the_folder_does_not_depend_on_env_files(folder, tmp_path):
    """Each script starts its run before it reads .env, as scripts/progress never does."""
    code = f"""
require {str(ROOT / "scripts" / "lib" / "progress.rb")!r}
ENV['PROGRESS_DIR'] = {str(tmp_path / "other")!r}
Progress.run('rebuild-summary', 7, []) {{ }}
"""
    subprocess.run(["ruby", "-e", code], check=True, capture_output=True)
    assert state(folder)["state"] == "done" and not (tmp_path / "other").exists()
    for name, begin, read in (("autocut", "with progress.run(", "    load_dotenv("), ("video-rough-cut", "with progress.run(", " load_dotenv("),
                              ("rebuild-summary", "lib/progress'", "\nDotenv.load")):
        text = (ROOT / "scripts" / name).read_text()
        assert 0 < text.index(begin) < text.index(read), name


def test_the_steps_of_the_local_summary_are_known_to_both_scripts():
    python = (ROOT / "scripts" / "lib" / "local-summary").read_text()
    names = re.findall(r'"([^"]+)"', re.search(r"^STEPS = .*$", python, re.M)[0])
    ruby = re.search(r"^LOCAL_STEPS = .*$", (ROOT / "scripts" / "rebuild-summary").read_text(), re.M)[0]
    assert names == re.findall(r"'([^']+)'", ruby)
