"""Who said what in the published episode, from the raw tracks' transcript and its alignment."""

import re

import numpy as np

from .audio import HOP
from .units import QUIET

CHANGE = 3.0     # cost of a new speaker where one is likely, in dB-seconds: at a new segment or a pause
INSIDE = 15.0    # the same in the middle of a segment, where a word's timing is often to blame
PAUSE = 0.3
MAX_DIFF = 12.0  # dB; beyond this a word is no more certain
TAIL = 25        # frames at the end of a word that tell who says it
LONG = 200       # characters after which a turn is broken at the next full stop

# What an ordinary episode has that is not in the raw tracks: the theme (26s) near the beginning, the
# closing music (7-10s) at the very end, jingles and laughter (up to 3.5s); 1.6-3.5% of it altogether.
THEME, CLOSING, JINGLE, SHARE = 30.0, 15.0, 5.0, 0.06


def select(words, pieces, starts, share=0.5, enough=0.12, late=0.2):
    """Words that were aired, in the order of the episode, with `at` in episode seconds.

    `pieces` are the raw spans that were aired and `starts` where each begins in the episode. Adding up
    the pieces is not enough: music inserted between two of them would be left out.

    Whisper stretches words over the silence and the fillers before them, so a
    word survives a cut if `share` of it, or `enough` seconds, was aired. Its times
    tend to be early too, hence `late`. Material aired twice is listed twice.
    """
    out = []
    for w in words:
        end = w["end"] + late
        length = max(end - w["start"], 0.02)
        lo = end - length
        groups = []  # each is one airing: pieces that hold successive parts of the word
        for (a, b), at in zip(pieces, starts):
            x, y = max(lo, a), min(end, b)
            if y <= x:
                continue
            if not groups or x < groups[-1]["until"] - 0.02:
                groups.append({"held": 0.0, "best": 0.0})
            g = groups[-1]
            g["held"], g["until"] = g["held"] + y - x, y
            if y - x > g["best"]:
                g["best"], g["at"] = y - x, float(at + x - a)
        out += [w | {"at": round(g["at"], 2)} for g in groups if g["held"] >= min(share * length, enough)]
    return sorted(out, key=lambda w: w["at"])


def theme(unmatched, length):
    """Span of the opening theme among those not in the raw tracks, or None."""
    return next((s for s in unmatched if s[0] < length / 2 and THEME - 10 <= s[1] - s[0] <= THEME), None)


def missing(unmatched, length):
    """Spans [start, end] of the episode that may be conversation the transcript lacks; empty if all is ordinary."""
    long = [s for s in unmatched if s[1] - s[0] > JINGLE]
    if long and long[-1][1] > length - 5 and long[-1][1] - long[-1][0] <= CLOSING:
        long.pop()
    music = theme(long, length)
    long = [s for s in long if s is not music]
    if not long and sum(b - a for a, b in unmatched) > SHARE * length:
        return unmatched  # many short ones
    return long


def speakers(words, levels):
    """Index of the louder microphone for each word, without flickering inside a sentence."""
    if not words:
        return []
    diff = np.zeros(len(words))
    for k, w in enumerate(words):
        # The end of a word is timed well; its start may reach back into the other speaker's words.
        end = int(w["end"] / HOP) + 2
        s = slice(max(0, min(int(w["start"] / HOP), end - 4), end - TAIL), end)
        loud = np.maximum(levels[0][s], levels[1][s]) > QUIET
        if loud.any():
            d = np.clip((levels[0][s] - levels[1][s])[loud], -MAX_DIFF, MAX_DIFF)
            diff[k] = d.mean() * loud.sum() * HOP
    cost, back = np.zeros(2), []
    for k, w in enumerate(words):
        last = words[k - 1]
        likely = w.get("seg") != last.get("seg") or w["start"] - last["end"] > PAUSE
        come = cost[::-1] - (CHANGE if likely else INSIDE)
        back.append(np.where(cost >= come, [0, 1], [1, 0]))
        cost = np.maximum(cost, come) + np.array([diff[k], -diff[k]])
    path = [int(cost.argmax())]
    for step in reversed(back[1:]):
        path.append(int(step[path[-1]]))
    return path[::-1]


def turns(words, who):
    """[{who, at, text}], one per uninterrupted stretch of speech."""
    out = []
    for k, (w, me) in enumerate(zip(words, who)):
        if out and out[-1]["who"] == me and not (
                len(out[-1]["text"]) > LONG and out[-1]["text"].endswith(("。", "?", "？", "!", "！"))):
            # Whisper often leaves out punctuation; its segments are the next best thing.
            apart = w.get("seg") != words[k - 1].get("seg") and not re.search(r"[、。?？!！\s]$", out[-1]["text"])
            out[-1]["text"] += " " + w["text"].lstrip() if apart else w["text"]
        else:
            out.append({"who": me, "at": w["at"], "text": w["text"].lstrip()})
    return out


# Only sounds that are never words. "あの", "まあ", "なんか" and the like depend on context.
_FILLER = re.compile(
    r"(?:(?<=[、。\s])|^)(?:え[えーぇ]*っ?と[ねー]*|え[ーぇ]+|あの[ーぉ]+|その[ーぉ]+|う[ーぅ]*ー+ん*|んー+|まあ?ー+|あー+)[、。]?")


def tidy(text):
    """Remove unmistakable fillers."""
    return _FILLER.sub("", text).lstrip("、。 ").strip()
