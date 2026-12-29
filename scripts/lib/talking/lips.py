"""Which of a few drawn mouths each person has at every frame, as in hand-drawn animation."""

import numpy as np

from . import voice

CLOSED, HALF, OPEN = range(3)
LOUD = (0.1, 0.6, 1.0)  # how loud speech is, as voice.follow() tells, when each fits best
LIVELY = 1.0    # how much louder and softer than the half second around it counts on top
HOLD = 0.133    # seconds that a mouth stays at least: no more than 7.5 changes a second
SHUT = 0.2      # the same for the closed one, or it would only twitch
LEAST = 0.3     # seconds that the mouth is open at least, even for the shortest remark
CHANGE = 0.25   # cost of a change, in frames of a mouth that is entirely wrong
SHORT = 0.6     # seconds; a remark shorter than this never closes the mouth midway


def _spells(own):
    """Where the person speaks, as [first, last) in HOPs, none shorter than LEAST."""
    out, least = [], round(LEAST / voice.HOP)
    for a, b in voice.runs(own):
        more = max(0, least - (b - a))
        a, b = max(0, a - more // 3), min(len(own), b + more - more // 3)
        if out and a - out[-1][1] < SHUT / voice.HOP:
            a = out.pop()[0]
        out.append((a, b))
    return out


def _steps(fps):
    """(states, costs): each state is (mouth, frames it has been there, frames since it was closed), the last two
    only up to what must be held, and costs[i, j] is that of going from i to j, infinite if not allowed."""
    hold, least = [round(t * fps) for t in (SHUT, HOLD, HOLD)], round(LEAST * fps)
    states = [(CLOSED, n, 0) for n in range(1, hold[CLOSED] + 1)]
    states += [(s, n, m) for s in (HALF, OPEN) for n in range(1, hold[s] + 1) for m in range(n, least + 1)]
    index = {q: k for k, q in enumerate(states)}
    costs = np.full((len(states), len(states)), np.inf)
    for (s, n, m), k in index.items():
        older = 0 if s == CLOSED else min(m + 1, least)
        costs[k, index[s, min(n + 1, hold[s]), older]] = 0
        if n == hold[s]:
            for new in {CLOSED, HALF, OPEN} - {s}:
                if new != CLOSED or m == least:
                    costs[k, index[new, 1, 0 if new == CLOSED else older or 1]] = CHANGE
    return states, costs


def shapes(heard, other, fps, frames):
    """The mouth at each frame: the best fit to the loudness that holds each one long enough. The whole of the
    sound is known beforehand, so this adds no delay."""
    v = voice.follow(heard, other)
    around = voice.blur(v["mouth"], 0.25)
    loud = np.clip(voice.at_frames(v["mouth"] + LIVELY * (v["mouth"] - around), fps, frames), 0, 1)
    cost = np.abs(loud[:, None] - LOUD)
    speech = np.zeros(frames, bool)
    edge = round(HOLD * fps)
    for a, b in _spells(v["own"]):
        a, b = round(a * voice.HOP * fps), round(b * voice.HOP * fps)
        speech[a:b] = True
        # Open from the first sound to the last, however soft they are.
        inside = slice(a + edge, b - edge) if (b - a) / fps >= SHORT else slice(0, 0)
        kept = cost[inside, CLOSED].copy()
        cost[a:b, CLOSED] = 5
        cost[inside, CLOSED] = kept
    cost[~speech] = (0, 5, 5)

    states, costs = _steps(fps)
    drawn = np.array([q[0] for q in states])
    total = np.full(len(states), np.inf)
    total[[q[0] == CLOSED for q in states]] = 0
    total[states.index((HALF, 1, 1))] = total[states.index((OPEN, 1, 1))] = 0
    back = np.empty((frames, len(states)), np.int16)
    for t in range(frames):
        if t:
            come = total[:, None] + costs
            back[t] = come.argmin(0)
            total = come.min(0)
        total = total + cost[t, drawn]
    path = [int(total.argmin())]
    for t in range(frames - 1, 0, -1):
        path.append(int(back[t, path[-1]]))
    return drawn[path[::-1]]
