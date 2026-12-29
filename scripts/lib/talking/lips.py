"""Which of a few drawn mouths each person has at every frame, as in hand-drawn animation.

The mouth of the illustration is open, and whoever is silent keeps it. Whoever speaks goes through the two
drawn ones, half open and closed, which are only ever passed through.
"""

import numpy as np

from . import voice

CLOSED, HALF, OPEN = range(3)
LOUD = (0.1, 0.55, 1.0)  # how loud speech is, as voice.follow() tells, when each fits best
LIVELY = 1.0    # how much louder and softer than the half second around it counts on top
HOLD = 0.133    # seconds that a mouth stays at least: no more than 7.5 changes a second
PASSING = (0.2, 0.27)  # seconds that the closed and the half open one stay at most
STILL = 0.4     # seconds after which an open mouth starts to look silent
PAUSE = 0.2     # seconds; at a pause this long the mouth goes back to that of the illustration
LEAST = 0.3     # seconds that the mouth moves at least, even for the shortest remark
CHANGE = 1.2    # cost of a change, in frames of a mouth that is entirely wrong
WRONG = 5.0     # cost of a frame with a mouth that should not be seen then


def _spells(own):
    """Where the person speaks, as [first, last) in HOPs, none shorter than LEAST."""
    out, least = [], round(LEAST / voice.HOP)
    for a, b in voice.runs(own):
        more = max(0, least - (b - a))
        a, b = max(0, a - more // 3), min(len(own), b + more - more // 3)
        if out and a - out[-1][1] < PAUSE / voice.HOP:
            a = out.pop()[0]
        out.append((a, b))
    return out


def _steps(fps):
    """(states, costs): each state is (mouth, frames it has been there), and costs[i, j] is that of going from i
    to j, infinite if not allowed. An open mouth may stay in its last state."""
    hold = round(HOLD * fps)
    most = [max(hold, round(t * fps)) for t in PASSING] + [max(hold, round(STILL * fps)) + 1]
    states = [(s, n) for s in (CLOSED, HALF, OPEN) for n in range(1, most[s] + 1)]
    index = {q: k for k, q in enumerate(states)}
    costs = np.full((len(states), len(states)), np.inf)
    for (s, n), k in index.items():
        if n < most[s]:
            costs[k, k + 1] = 0
        elif s == OPEN:
            costs[k, k] = 0
        if n >= hold:
            for new in {CLOSED, HALF, OPEN} - {s}:
                costs[k, index[new, 1]] = CHANGE
    return states, costs


def shapes(heard, other, fps, frames):
    """The mouth at each frame: the best fit to the loudness that holds each one long enough. The whole of the
    sound is known beforehand, so this adds no delay."""
    v = voice.follow(heard, other, gap=PAUSE)
    around = voice.blur(v["mouth"], 0.25)
    loud = np.clip(voice.at_frames(v["mouth"] + LIVELY * (v["mouth"] - around), fps, frames), 0, 1)
    states, costs = _steps(fps)
    drawn = np.array([q[0] for q in states])
    still = len(states) - 1  # open for long
    cost = np.abs(loud[:, None] - np.array(LOUD)[drawn])
    speech = np.zeros(frames, bool)
    first = round(HOLD * fps)
    for a, b in _spells(v["own"]):
        a, b = round(a * voice.HOP * fps), round(b * voice.HOP * fps)
        speech[a:b] = True
        # The movement starts with the voice, and a short remark is all movement.
        cost[a:b if (b - a) <= 2 * LEAST * fps else a + first, drawn == OPEN] += 2
    cost[speech, still] += 1
    cost[~speech] = np.where(drawn == OPEN, 0, WRONG)

    total = np.where(drawn == OPEN, 0.0, np.inf)
    back = np.zeros((frames, len(states)), np.int16)
    for t in range(frames):
        if t:
            come = total[:, None] + costs
            back[t] = come.argmin(0)
            total = come.min(0)
        total = total + cost[t]
    path = [int(total.argmin())]
    for t in range(frames - 1, 0, -1):
        path.append(int(back[t, path[-1]]))
    return drawn[path[::-1]]
