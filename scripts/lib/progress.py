"""How far a long script has come: on stderr for whoever runs it, and in a file for anybody else.

    with progress.run("autocut", "203", ["音量の測定", "文字起こし"]):
        with progress.step("文字起こし"):
            progress.expect(2160, unit=progress.CLOCK)  # only what can really be measured
            progress.advance(30)

Everything here does nothing outside of a run, so the libraries can report without knowing who called
them. A share is only shown where one was measured; there is no guess of the time that is left.

The file never holds what is said in an episode or the value of a setting: messages of exceptions
may quote both, so only those of `Failure.brief` and of sys.exit() are kept, the latter without settings.
`scripts/progress` reads the files; scripts/lib/progress.rb writes the same ones.
"""

import json
import os
import re
import shutil
import signal
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

RESUME = "PROGRESS_RESUME"  # file of a run that another process started and this one continues
CLOCK, SHARE = "clock", "share"  # units: seconds shown as 12:34, and a bare percentage
BEAT = 5.0       # seconds between two updates of the file when nothing moves
DRAW, SAVE = 0.25, 1.0  # seconds that lie between two updates at least, on a terminal and in the file
LINE = 60.0      # the same for lines that cannot be overwritten, in a log
QUIET = 60.0     # seconds without an update after which a live process counts as not responding
GONE = 600.0     # and after which it is taken for another one that got the same PID
KEEP = timedelta(days=30)
SECRET = 6       # characters; shorter values of settings are ordinary words and numbers


class Failure(RuntimeError):
    """An error of which `brief` may be written down, while `detail` may quote the conversation."""

    def __init__(self, brief, detail=None):
        super().__init__(brief if detail is None else f"{brief}: {detail}")
        self.brief = brief


def folder():
    if os.environ.get("PROGRESS_DIR"):
        return Path(os.environ["PROGRESS_DIR"]).expanduser()
    return Path(os.environ.get("XDG_STATE_HOME") or "~/.local/state").expanduser() / "dining.fm" / "progress"


def now():
    return datetime.now().astimezone()


def stamp(moment):
    return moment.isoformat(timespec="seconds")


def clock(seconds):
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def spent(seconds):
    if seconds < 60:
        return f"{seconds:.1f}秒"
    s = round(seconds)
    return f"{s // 3600}時間{s // 60 % 60:02}分" if s >= 3600 else f"{s // 60}分{s % 60:02}秒"


def lasted(seconds):
    """The same without fractions, for what still goes on."""
    return f"{int(seconds)}秒" if seconds < 60 else spent(seconds)


def measured(part):
    """Text of the measured progress, as "45% (16:12/36:00)", or an empty string."""
    done, total, unit = part["done"], part["total"], part["unit"]
    what = [part["what"]] if part["what"] else []
    if total and total > 1 or total and unit == SHARE:
        share = f"{min(100, int(100 * done / total))}%"
        if unit == CLOCK:
            share += f" ({clock(done)}/{clock(total)})"
        elif unit != SHARE:
            share += f" ({done}/{total}{unit})"
        what.append(share)
    return " ".join(what)


def without_settings(text):
    """The text with the values of the environment, which includes .env, replaced by their names."""
    values = {}
    for name, value in os.environ.items():
        if len(value) >= SECRET and value != os.environ.get("USER"):  # which is also the name of a speaker
            values.setdefault(value, name)
            if value.startswith(("/", "~")):
                values.setdefault(str(Path(value).expanduser().resolve()), name)
    if not values:
        return text
    longest_first = sorted(values, key=len, reverse=True)
    return re.sub("|".join(map(re.escape, longest_first)), lambda m: f"${values[m[0]]}", text)


def reason(error):
    """What to write down about an error."""
    if isinstance(error, Failure):
        return error.brief
    if isinstance(error, SystemExit):
        return without_settings(error.code)[:300] if isinstance(error.code, str) else f"終了コード {error.code}"
    at = error.__traceback__
    while at and at.tb_next:
        at = at.tb_next
    where = f" ({Path(at.tb_frame.f_code.co_filename).name}:{at.tb_lineno})" if at else ""
    return f"{type(error).__name__}{where}。詳しくは実行した画面を参照"


class Run:
    def __init__(self, script, episode, steps):
        self.lock = threading.RLock()  # a signal handler may come in while this thread holds it
        self.over, self.warned = threading.Event(), False
        self.terminal, self.drawn = sys.stderr.isatty(), False
        self.started = time.monotonic()
        self.begun = self.moved = None  # of the step: when it began, and when the terminal or log last showed it
        self.saved = 0.0
        self.hit = self.fresh = False
        self.asked = [0, 0]  # answers from the cache, and all of them
        resumed = os.environ.pop(RESUME, None)
        self.lender = None
        if resumed:
            try:
                self.path, self.state = Path(resumed), json.loads(Path(resumed).read_text())
                self.lender, self.state["pid"] = self.state["pid"], os.getpid()
            except (OSError, ValueError, KeyError):
                resumed = None
        if not resumed:
            moment = now()
            name = re.sub(r"[^\w.-]+", "_", f"{moment:%Y%m%d-%H%M%S}-{script}-{episode}-{os.getpid()}")
            self.path = folder() / f"{name}.json"
            self.state = {"script": script, "episode": str(episode), "pid": os.getpid(), "state": "running", "reason": None,
                          "started": stamp(moment), "updated": None, "finished": None, "steps": list(steps),
                          "step": None, "progress": None, "times": []}
        self._tidy()
        self.save()

    def _tidy(self):
        """Forget runs of long ago."""
        try:
            for old in folder().glob("*.json"):
                if time.time() - old.stat().st_mtime > KEEP.total_seconds():
                    old.unlink()
        except OSError:
            pass

    def save(self):
        with self.lock:
            self.saved = time.monotonic()
            self.state["updated"] = stamp(now())
            tmp = self.path.with_suffix(".tmp")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1) + "\n")
                tmp.replace(self.path)
            except OSError as error:  # the work itself matters more
                if not self.warned:
                    self.warned = True
                    self.log(f"WARNING: 進み具合をファイルに書けません: {error}")

    # What is seen

    def log(self, message):
        with self.lock:
            if self.drawn:
                sys.stderr.write("\r\x1b[K")
                self.drawn = False
            print(message, file=sys.stderr, flush=True)

    def head(self):
        step = self.state["step"]
        return f"[{step['number']}/{step['total']}] {step['name']}"

    def show(self):
        """The current step, over its line on a terminal and as a line of its own elsewhere."""
        self.moved = time.monotonic()
        part = self.state["progress"]
        text = " ".join(filter(None, [self.head(), part and measured(part), f"{lasted(self.moved - self.begun)}経過"]))
        if not self.terminal:
            return self.log(text)
        room, out = shutil.get_terminal_size().columns - 1, ""
        for c in text:
            room -= 2 if unicodedata.east_asian_width(c) in "WFA" else 1
            if room < 0:
                break
            out += c
        sys.stderr.write(f"\r{out}\x1b[K")
        sys.stderr.flush()
        self.drawn = True

    def touch(self, least_shown, least_saved):
        """Show and save if the last time was long enough ago."""
        t = time.monotonic()
        if self.begun is not None and t - self.moved >= (least_shown if self.terminal else LINE):
            self.show()
        if t - self.saved >= least_saved:
            self.save()

    def beat(self):
        while not self.over.wait(1.0):
            with self.lock:
                if not self.over.is_set():
                    self.touch(0.9, BEAT)

    # What happens

    def begin(self, name):
        with self.lock:
            steps = self.state["steps"]
            if name not in steps:
                steps.append(name)
            self.state["step"] = {"number": steps.index(name) + 1, "total": len(steps), "name": name, "started": stamp(now())}
            self.state["progress"] = None
            self.begun = self.moved = time.monotonic()
            self.hit, self.fresh, self.asked = False, False, [0, 0]
            if self.terminal:
                self.show()
            else:
                self.log(self.head())
            self.save()

    def end(self, failed=False):
        with self.lock:
            if self.begun is None:
                return
            seconds = time.monotonic() - self.begun
            cached = self.hit and not self.fresh and not failed
            self.state["times"].append({"name": self.state["step"]["name"], "seconds": round(seconds, 1), "cached": cached})
            hits, every = self.asked
            notes = [spent(seconds)] + (["キャッシュを使用"] if cached else [f"{every}問中{hits}問はキャッシュ"] if hits else [])
            self.begun = None
            word = "" if not failed else "中断 " if self.state["state"] == "interrupted" else "失敗 "
            self.log(f"{self.head()}: {word}{'、'.join(notes)}")
            self.save()

    def finish(self, state, why=None):
        with self.lock:
            if self.over.is_set():
                return
            self.over.set()
            if self.drawn and state != "done":  # leave the line that tells where it stopped
                sys.stderr.write("\n")
                self.drawn = False
            if self.lender and state == "done":  # the process that started the run goes on with it
                self.state["pid"] = self.lender
            else:
                self.state |= {"state": state, "reason": why, "finished": stamp(now())}
                if state == "done":
                    self.log(f"完了: 合計 {spent(time.monotonic() - self.started)}")
            self.save()


current = None


@contextmanager
def run(script, episode, steps=()):
    """Report everything inside as one run of `script`."""
    global current
    mine = current = Run(script, episode, steps)
    before = {}

    def stopped(number, frame):
        """Written down at once: threads may take minutes to end. Then the signal does what it always did."""
        mine.finish("interrupted", signal.Signals(number).name)
        signal.signal(number, before[number])
        if callable(before[number]):
            before[number](number, frame)
        else:
            os.kill(os.getpid(), number)

    if threading.current_thread() is threading.main_thread():
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            if signal.getsignal(number) not in (signal.SIG_IGN, None):
                before[number] = signal.signal(number, stopped)
    threading.Thread(target=mine.beat, daemon=True).start()
    try:
        yield mine
    except KeyboardInterrupt:
        mine.finish("interrupted", "SIGINT")
        raise
    except BaseException as error:
        fine = isinstance(error, SystemExit) and error.code in (None, 0)
        mine.finish("done" if fine else "failed", None if fine else reason(error))
        raise
    else:
        mine.finish("done")
    finally:
        current = None
        for number, old in before.items():
            signal.signal(number, old)


def plan(steps):
    """The names of the steps, once it is known which there will be."""
    if current:
        with current.lock:
            current.state["steps"] = list(steps)
            current.save()


@contextmanager
def step(name):
    if not current:
        yield
        return
    mine = current
    mine.begin(name)
    try:
        yield
    except BaseException:
        mine.end(failed=True)
        raise
    mine.end()


def expect(total, what=None, unit=""):
    """From here on `total` of something is measured; None if this part cannot be."""
    if current and current.begun is not None:
        with current.lock:
            current.state["progress"] = {"done": 0, "total": total, "unit": unit, "what": what}
            current.touch(DRAW, SAVE)


def at(done):
    if current and current.begun is not None and current.state["progress"]:
        with current.lock:
            current.state["progress"]["done"] = round(done, 3)
            current.touch(DRAW, SAVE)


def advance(by=1, cached=None):
    """One more is done; `cached` tells of an answer whether it was there already."""
    if current and current.begun is not None:
        with current.lock:
            if cached is not None:
                current.hit |= cached
                current.fresh |= not cached
                current.asked[0] += cached
                current.asked[1] += 1
            if part := current.state["progress"]:
                part["done"] = round(part["done"] + by, 3)
            current.touch(DRAW, SAVE)


def cached():
    """The result of this step was there already."""
    if current:
        current.hit = True


def working():
    """It was not, whatever parts of it are."""
    if current:
        current.fresh = True


def log(message):
    if current:
        current.log(message)
    else:
        print(message, file=sys.stderr, flush=True)


# Reading, for scripts/progress

def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def load(moment=None):
    """Every run that is still known, the latest first. A run that was killed is "stopped", and one that is
    there but has not reported for a while is "silent"."""
    moment, out = moment or now(), []
    for path in sorted(folder().glob("*.json"), reverse=True):
        try:
            state = json.loads(path.read_text())
            quiet = (moment - datetime.fromisoformat(state["updated"])).total_seconds()
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if state["state"] == "running" and (quiet > GONE or not alive(state["pid"])):
            state |= {"state": "stopped", "reason": "記録を残さずに終わった(強制終了など)"}
        elif state["state"] == "running" and quiet > QUIET:
            state["state"] = "silent"
        out.append(state | {"file": str(path), "quiet": round(quiet)})
    return out


def ended(state):
    """When a run ended, as far as that is known."""
    return datetime.fromisoformat(state["finished"] or state["updated"])


STATES = {"running": "実行中", "silent": "応答なし", "done": "完了", "failed": "失敗", "interrupted": "中断", "stopped": "停止"}


def describe(state, moment=None):
    moment = moment or now()
    since = lambda text, until=moment: lasted((until - datetime.fromisoformat(text)).total_seconds())
    step, words = state["step"], [STATES.get(state["state"], state["state"])]
    if step and state["state"] != "done":
        words.append(f"[{step['number']}/{step['total']}] {step['name']}")
        if state["progress"]:
            words.append(measured(state["progress"]))
    if state["state"] in ("running", "silent"):
        words += [f"工程 {since(step['started'])}経過" if step else "準備中", f"全体 {since(state['started'])}経過",
                  f"{state['quiet']}秒前に更新", f"PID {state['pid']}"]
    else:
        end = ended(state)
        words += [f"全体 {since(state['started'], end)}", f"{end:%m/%d %H:%M} に終了"]
    if state["reason"]:
        words.append(f"理由: {state['reason']}")
    return f"{state['script']} {state['episode']}: " + " | ".join(filter(None, words))
