"""Recover the edits of a published episode by aligning the final mp3 to the raw tracks.

Used for evaluation only. The result is an estimate: a boundary that falls in
near-silence, or under music, is uncertain, and `conf` says so.
"""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import progress

from . import audio

RATE = 5512          # enough for the 200-1200 Hz band used for matching
BAND = (200, 1200)
HOP_SAMPLES = 110    # about 20 ms
HOP = HOP_SAMPLES / RATE
WIN = 0.10
WIDTH, STEP = 3.0, 5.0  # seconds; windows of the coarse scan
SWITCH = 2.5         # Viterbi cost of changing offset, in units of perfect-match hops
UNKNOWN = 0.35       # match level below which "no idea" wins


def _bandpass(x):
    n = 2 ** int(np.ceil(np.log2(len(x))))
    spec = np.fft.rfft(x, n)
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spec[(freq < BAND[0]) | (freq > BAND[1])] = 0
    return np.fft.irfft(spec, n)[: len(x)].astype(np.float64)


def _search(mix, raws, energies, start, width, lo, hi):
    """Best (offset, score) of mix[start:start+width] over raw positions [lo, hi)."""
    piece = mix[start:start + width]
    norm = np.sqrt((piece ** 2).sum()) + 1e-9
    lo, hi = max(0, int(lo)), min(len(raws[0]) - width, int(hi))
    if hi - lo < 2:
        return 0, 0.0
    n = 2 ** int(np.ceil(np.log2(hi - lo + width)))
    conj = np.conj(np.fft.rfft(piece, n))
    best = (0, 0.0)
    for raw, cum in zip(raws, energies):
        corr = np.fft.irfft(np.fft.rfft(raw[lo:hi + width], n) * conj, n)[: hi - lo]
        level = np.sqrt(np.maximum(cum[lo + width:hi + width] - cum[lo:hi], 1e-9))
        ncc = np.abs(corr) / (level * norm)
        j = int(ncc.argmax())
        if ncc[j] > best[1]:
            best = (lo + j - start, float(ncc[j]))
    return best


def _fit(mix, a, b, offset, t0, t1):
    """R^2 of the mix explained by the raw tracks at `offset`, per hop in [t0, t1)."""
    hop, win = HOP_SAMPLES, int(WIN * RATE)
    s0, s1 = t0 * hop - win // 2, t1 * hop + win
    out = np.zeros(t1 - t0)
    get = lambda x, i, j: np.pad(x[max(0, i):max(0, j)], (min(j - i, max(0, -i)), 0))
    m, p, q = get(mix, s0, s1), get(a, s0 + offset, s1 + offset), get(b, s0 + offset, s1 + offset)
    size = min(len(m), len(p), len(q))
    if size <= win:
        return out
    m, p, q = m[:size], p[:size], q[:size]

    def roll(x):
        c = np.concatenate([[0], np.cumsum(x)])
        return c[win::1][: size - win + 1] - c[: size - win + 1]

    mm, pp, qq, mp, mq, pq = (roll(x)[::hop] for x in (m * m, p * p, q * q, m * p, m * q, p * q))
    det = pp * qq - pq * pq
    # With one track silent, or both alike, there is no joint fit: the better single one counts.
    one = np.maximum(*(np.where(e > 1e-9 * max(pp.max(), qq.max()), c * c / np.maximum(e, 1e-18), 0)
                       for e, c in ((pp, mp), (qq, mq))))
    r2 = np.where(det > 1e-6 * pp * qq,
                  (mp * mp * qq - 2 * mp * mq * pq + mq * mq * pp) / (det + 1e-18), one) / (mm + 1e-12)
    k = min(len(r2), len(out))
    out[:k] = np.clip(r2[:k], 0, 1)
    return out


def recover(mix_path, track_paths, cache_file=None):
    """Return {range, cuts, pieces, starts, unmatched, length}: the raw span the episode covers, what was removed
    from it, the raw spans [start, end] that were aired, in the order of the episode, the second of the
    episode at which each of them starts, and the spans of the episode itself, `length` seconds long,
    that were found nowhere in the raw tracks."""
    if cache_file and cache_file.exists():
        if audio.is_cached(cache_file, (mix_path, *track_paths)):
            kept = json.loads(cache_file.read_text())
            if "starts" in kept:  # older files lack it
                progress.cached()
                return kept

    progress.expect(None, "音声の読み込み")
    a, b = map(_bandpass, audio.same_length([audio.load(p, RATE) for p in track_paths]))
    mix = _bandpass(audio.load(mix_path, RATE))
    raws = (a, b)
    energies = [np.concatenate([[0], np.cumsum(x ** 2)]) for x in raws]

    def scan(what, width, step, bounds):
        starts = range(0, len(mix) - int(width * RATE), int(step * RATE))
        progress.expect(len(starts), what, progress.SHARE)

        def search(s):
            found = _search(mix, raws, energies, s, int(width * RATE), *bounds(s))
            progress.advance()
            return found
        with ThreadPoolExecutor(6) as pool:
            res = list(pool.map(search, starts))
        return np.array(starts), np.array([r[0] for r in res]), np.array([r[1] for r in res])

    # Coarse offsets, then a dense search around them.
    slack = max(0, len(a) - len(mix)) + 60 * RATE
    st, off, sc = scan("粗い照合", WIDTH, STEP, lambda s: (s - 60 * RATE, s + slack))
    good = sc > 0.55
    if not good.any():
        raise RuntimeError("the published episode does not match the raw tracks anywhere")
    st, off = st[good], off[good]
    med = np.array([np.median(off[max(0, i - 3):i + 4]) for i in range(len(off))])
    keep = np.abs(off - med) < 60 * RATE
    st, off = st[keep], off[keep]
    guess = lambda s: np.interp(s, st, off)
    st2, off2, sc2 = scan("細かい照合", 0.6, 0.2, lambda s: (s + guess(s) - 8 * RATE, s + guess(s) + 8 * RATE))

    progress.expect(None, "切れ目の判定")
    # Offsets seen near each other in time become Viterbi states.
    hops = len(mix) // HOP_SAMPLES
    sec = st2 / RATE
    states = []
    for t, o, s in zip(np.r_[sec, st / RATE], np.r_[off2, off], np.r_[sc2, np.full(len(st), 0.9)]):
        if s < 0.6:
            continue
        for q in states:
            if abs(q["off"] - o) <= 2 and q["t0"] - 6 <= t <= q["t1"] + 6:
                q["t0"], q["t1"], q["n"] = min(q["t0"], t), max(q["t1"], t), q["n"] + 1
                if s > q["best"]:
                    q["best"], q["off"] = s, o
                break
        else:
            states.append({"off": o, "t0": t, "t1": t, "n": 1, "best": s})
    states = [q for q in states if q["n"] >= 2 or q["best"] > 0.8]

    score = np.full((len(states) + 1, hops), -1.0)
    score[-1] = UNKNOWN
    for i, q in enumerate(states):
        # Around a long jump only the coarse scan finds the offset, up to a step and a width away.
        t0 = max(0, int((q["t0"] - STEP) / HOP))
        t1 = min(hops, int((q["t1"] + STEP + WIDTH) / HOP))
        score[i, t0:t1] = _fit(mix, a, b, int(q["off"]), t0, t1)

    cost = np.zeros(len(score))
    back = np.zeros(score.shape, np.int32)
    for t in range(hops):
        j = int(cost.argmax())
        stay = cost >= cost[j] - SWITCH
        back[:, t] = np.where(stay, np.arange(len(cost)), j)
        cost = np.where(stay, cost, cost[j] - SWITCH) + score[:, t]
    path = np.empty(hops, np.int32)
    path[-1] = cost.argmax()
    for t in range(hops - 1, 0, -1):
        path[t - 1] = back[path[t], t]

    runs, unmatched = [], []
    edges = np.flatnonzero(np.diff(path)) + 1
    for i, j in zip(np.r_[0, edges], np.r_[edges, hops]):
        if path[i] < len(states):
            runs.append((i, j, path[i]))
        else:
            unmatched.append([round(float(t * HOP), 3) for t in (i, j)])
    cuts = []
    pieces = [[t * HOP + states[p]["off"] / RATE for t in (i, j)] for i, j, p in runs]
    for k, ((i0, i1, p), (j0, j1, q)) in enumerate(zip(runs, runs[1:])):
        op, oq = states[p]["off"] / RATE, states[q]["off"] / RATE
        if oq - op < 0.03:
            if op - oq < 0.03:  # nothing happened here, it was just too quiet to tell
                pieces[k][1] = pieces[k + 1][0] = (i1 + j0) / 2 * HOP + op
            continue
        # Between the two runs nothing matched well: split where the evidence is best.
        x, y = max(i0, i1 - 5), min(j1, j0 + 5)
        gain = np.maximum(score[p, x:y], 0) - np.maximum(score[q, x:y], 0)
        split = x + int(np.concatenate([[0], np.cumsum(gain)]).argmax())
        before, after = slice(max(i0, split - 20), split), slice(split, min(j1, split + 20))
        conf = min(np.maximum(score[p, before], 0).mean() if split > i0 else 0,
                   np.maximum(score[q, after], 0).mean() if split < j1 else 0)
        at = split * HOP
        pieces[k][1], pieces[k + 1][0] = at + op, at + oq
        cuts.append({"start": round(at + op, 3), "end": round(at + oq, 3), "mix": round(at, 3),
                     "conf": round(float(conf), 3), "unmatched": round((j0 - i1) * HOP, 2)})
    aired = [i for i, r in enumerate(runs) if (r[1] - r[0]) * HOP > 1]
    if not aired:
        raise RuntimeError("the published episode could not be aligned with the raw tracks")
    first, last = runs[aired[0]], runs[aired[-1]]
    starts = [piece[0] - states[p]["off"] / RATE for piece, (_, _, p) in zip(pieces, runs)]
    result = {"range": [round(first[0] * HOP + states[first[2]]["off"] / RATE, 3),
                        round(last[1] * HOP + states[last[2]]["off"] / RATE, 3)],
              "cuts": cuts, "pieces": [[round(x, 3) for x in piece] for piece in pieces],
              "starts": [round(float(x), 3) for x in starts],
              "unmatched": unmatched, "length": round(hops * HOP, 3)}
    if cache_file:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(result))
    return result


def opening(truth):
    """Raw time at which the published episode starts."""
    first = truth["cuts"][0] if truth["cuts"] else None
    return first["start"] - first["mix"] if first else truth["range"][0]
