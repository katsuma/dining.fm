"""Turn unit decisions into cut positions."""

PAUSE_OVER = 0.50    # pauses longer than this are shortened...
PAUSE_KEEP = 0.30    # ...to this
REMOVE_KEEP = 0.25   # pause left where units were removed
TAIL, HEAD = 0.6, 0.4  # how the remaining pause is shared: after the last word, before the next
MIN_GAIN = 0.20      # a removal must save this much, or it is not worth the risk
LOOSE = 0.05         # a unit with less silence than this beside it runs into its neighbour
MIN_CUT = 0.10       # not worth a region boundary below this


def _worthwhile(units, d):
    """When in doubt, do not cut."""
    first, last = units[d["from"]], units[d["to"]]
    if any(u["both"] for u in units[d["from"]: d["to"] + 1]):
        return False  # the other speaker is talking too
    if d["confidence"] != "high" and min(first["before"], last["after"]) < LOOSE:
        return False
    return last["end"] + last["after"] - first["start"] + first["before"] - REMOVE_KEEP >= MIN_GAIN


def plan(units, decisions):
    """Return [{start, end, kind, reason, text}] in raw seconds, both tracks alike."""
    decisions = [d for d in decisions if _worthwhile(units, d)]
    removed = {}
    for d in decisions:
        for k in range(d["from"], d["to"] + 1):
            removed[k] = d
    kept = [u for u in units if u["id"] not in removed]
    cuts = []
    for prev, nxt in zip(kept, kept[1:]):
        inside = units[prev["id"] + 1: nxt["id"]]
        gap = nxt["start"] - prev["end"]
        if inside:
            why = removed[inside[0]["id"]]
            kind, reason = why["kind"], why["reason"]
            quiet = gap - sum(u["end"] - u["start"] for u in inside)
            keep = min(REMOVE_KEEP, quiet)
        elif gap > PAUSE_OVER:
            kind, reason, keep = "pause", f"{gap:.2f}s pause", PAUSE_KEEP
        else:
            continue
        start = prev["end"] + min(keep * TAIL, prev["after"])
        end = nxt["start"] - min(keep * HEAD, nxt["before"])
        if end - start < MIN_CUT:
            continue
        cuts.append({
            "start": round(start, 2), "end": round(end, 2), "kind": kind, "reason": reason,
            "text": " ".join(x for u in inside for x in u["kana"] if x)})
    return cuts
