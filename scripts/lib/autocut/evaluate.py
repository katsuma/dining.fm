"""Compare generated cuts with the edits recovered from the published episode."""

import numpy as np

from .plan import talk_start
from .truth import opening as opening_of

STEP = 0.01
THEME = 20.0      # longer removals are whole topics: out of scope, ignored
LOW_CONF = 0.4    # recovered cuts below this are neither right nor wrong


def _mask(spans, size, grow=0.0):
    m = np.zeros(size, bool)
    for a, b in spans:
        m[max(0, round((a - grow) / STEP)): max(0, round((b + grow) / STEP))] = True
    return m


def compare(cuts, truth, duration, tolerance=0.25):
    """`cuts` are [{start, end, kind}]. Returns seconds and ratios, overall and per kind."""
    size = int(duration / STEP) + 1
    real, ignored = [], []
    for t in truth["cuts"]:
        bad = t["end"] - t["start"] >= THEME or t["conf"] < LOW_CONF or t["unmatched"] > 1
        (ignored if bad else real).append((t["start"], t["end"]))
    scope = _mask([truth["range"]], size) & ~_mask(ignored, size, 0.3)
    want, near = _mask(real, size) & scope, _mask(real, size, tolerance) & scope

    def measure(items):
        spans = [(c["start"], c["end"]) for c in items]
        got = _mask(spans, size) & scope
        total, hit = got.sum() * STEP, (got & want).sum() * STEP
        inside = [(a, b) for a, b in spans if scope[int((a + b) / 2 / STEP)]]
        good = sum(want[int(a / STEP): max(int(a / STEP) + 1, int(b / STEP))].mean() >= 0.5 for a, b in inside)
        ratio = lambda x, y: round(float(x / y), 3) if y else None
        return {"cuts": len(inside), "seconds": round(float(total), 1),
                "precision": ratio(hit, total),
                "precision_tolerant": ratio((got & near).sum() * STEP, total),
                "cuts_confirmed": ratio(good, len(inside)),
                "recall": ratio(hit, want.sum() * STEP)}

    result = {"real_cuts": len(real), "real_seconds": round(float(want.sum() * STEP), 1),
              "ignored_real_cuts": len(ignored), "all": measure([c for c in cuts if c["kind"] != "opening"])}
    for kind in sorted({c["kind"] for c in cuts} - {"opening"}):
        result[kind] = measure([c for c in cuts if c["kind"] == kind])
    if any(c["kind"] == "opening" for c in cuts):  # negative: starts earlier than the published episode
        result["opening_error"] = round(talk_start(cuts) - opening_of(truth), 2)
    got = _mask([(c["start"], c["end"]) for c in cuts], size) & scope
    result["real_cuts_touched"] = round(float(np.mean(
        [got[int(a / STEP): int(b / STEP) + 1].any() for a, b in real])), 3) if real else None
    return result
