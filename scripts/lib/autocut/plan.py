"""Turn unit decisions into cut positions."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Style:
    pause_over: float     # pauses longer than this are shortened...
    pause_keep: float     # ...to this
    remove_keep: float    # pause left where units were removed
    loudest_edge: float   # dB allowed where a removed unit runs into its neighbour
    unheard: tuple        # confidence needed to remove sound in which no kana was recognised
    kinds: tuple = ("filler", "restart")
    confidence: tuple = ("high", "medium")


STYLES = {
    "tight": Style(pause_over=0.40, pause_keep=0.20, remove_keep=0.20, loudest_edge=-14.0,
                   unheard=("high",)),
    "gentle": Style(pause_over=0.50, pause_keep=0.30, remove_keep=0.25, loudest_edge=float("inf"),
                    unheard=("high", "medium")),
}
TAIL, HEAD = 0.6, 0.4  # how the remaining pause is shared: after the last word, before the next
MIN_GAIN = 0.20      # a removal must save this much, or it is not worth the risk
LOOSE = 0.05         # a unit with less silence than this beside it runs into its neighbour
MIN_CUT = 0.10       # not worth a region boundary below this
LEAD = 0.10          # room left before the first word of the episode


def _worthwhile(units, d, style):
    """When in doubt, do not cut."""
    if d["kind"] not in style.kinds or d["confidence"] not in style.confidence:
        return False
    first, last = units[d["from"]], units[d["to"]]
    if any(u["both"] for u in units[d["from"]: d["to"] + 1]):
        return False  # the other speaker is talking too
    if d["confidence"] not in style.unheard and not any(any(u["kana"]) for u in units[d["from"]: d["to"] + 1]):
        return False  # it may be speech after all
    joined = [edge for gap, edge in ((first["before"], first["edges"][0]), (last["after"], last["edges"][1]))
              if gap < LOOSE]
    if joined and (d["confidence"] != "high" or max(joined) > style.loudest_edge):
        return False
    return last["end"] + last["after"] - first["start"] + first["before"] - style.remove_keep >= MIN_GAIN


def plan(units, decisions, style="tight", opening=None):
    """Return [{start, end, kind, reason, text}] in raw seconds, both tracks alike.

    Everything before the unit `opening` goes: it is the sound check.
    """
    style = STYLES[style]
    cuts = []
    if opening:
        first = units[opening]
        end = first["start"] - min(LEAD, first["before"] / 2)
        cuts.append({"start": 0.0, "end": round(end, 2), "kind": "opening", "reason": "sound check", "text": ""})
    decisions = [d for d in decisions if d["from"] >= (opening or 0) and _worthwhile(units, d, style)]
    removed = {}
    for d in decisions:
        for k in range(d["from"], d["to"] + 1):
            removed[k] = d
    kept = [u for u in units if u["id"] >= (opening or 0) and u["id"] not in removed]
    if not kept:
        return cuts
    # The ends of the recording stand in for neighbours, so that a removal there is cut too.
    head = {"id": (opening or 0) - 1, "end": cuts[0]["end"] if cuts else 0.0, "after": 0.0}
    tail = {"id": len(units), "start": round(units[-1]["end"] + units[-1]["after"], 2), "before": 0.0}
    for prev, nxt in zip([head, *kept], [*kept, tail]):
        inside = units[prev["id"] + 1: nxt["id"]]
        if not inside and (prev is head or nxt is tail):
            continue  # silence before the first word or after the last stays
        gap = nxt["start"] - prev["end"]
        if inside:
            why = removed[inside[0]["id"]]
            kind, reason = why["kind"], why["reason"]
            quiet = gap - sum(u["end"] - u["start"] for u in inside)
            keep = min(style.remove_keep, quiet)
        elif gap > style.pause_over:
            kind, reason, keep = "pause", f"{gap:.2f}s pause", style.pause_keep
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


def talk_start(cuts):
    """Raw time of the first sound that is kept: a removal may follow the sound check directly."""
    at = 0.0
    for c in cuts:
        if c["start"] > at:
            break
        at = c["end"]
    return at
