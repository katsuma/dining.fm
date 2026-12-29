"""The transcript in episode time, with its corrections, searchable by phrase."""

import difflib
import re
import unicodedata

LONG = 40  # characters after which a line is broken at the next pause


def plain(text):
    """What counts when phrases are compared: no case, width, spaces or punctuation."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).lower() if c.isalnum() or c in "ー々")


def clock(t):
    t = round(t, 1)
    return f"{int(t // 60)}:{t % 60:04.1f}"


def _corrected(words, corrections):
    """[(text, start, end)]; a replaced stretch keeps its time. Corrections name a line of the summary."""
    out, by_line = [], {}
    for c in corrections:
        by_line.setdefault(c["line"], {}).setdefault(c["from"].replace(" ", ""), c["to"])
    lines = {}
    for w in words:
        lines.setdefault(w["line"], []).append(w)
    for n, group in lines.items():
        chars = [(c, w) for w in group for c in w["text"] if not c.isspace()]
        text = "".join(c for c, _ in chars)
        table, at = by_line.get(n, {}), 0
        parts = re.finditer("|".join(map(re.escape, sorted(table, key=len, reverse=True))), text) if table else ()
        for m in [*parts, None]:
            stop = m.start() if m else len(chars)
            out += [(c, w["at"], w["until"], w["seg"]) for c, w in chars[at:stop]]
            if m:
                first, last = chars[m.start()][1], chars[m.end() - 1][1]
                out.append((table[m[0]], first["at"], last["until"], first["seg"]))
                at = m.end()
    return out


class Speech:
    def __init__(self, words, corrections, end):
        self.end = end
        pieces = _corrected(words, corrections)
        raw = [(w["text"], w["at"], w["until"], w["seg"]) for w in words]
        self._texts = [self._index(p) for p in (pieces, raw)]
        self.lines, last = [], None
        for text, start, until, seg in pieces:
            line = self.lines[-1] if self.lines else None
            if line and (seg == last or (len(line["text"]) < 12 and start - line["end"] < 0.4)) and not (
                    len(line["text"]) > LONG and start - line["end"] > 0.15):
                line["text"] += text
                line["end"] = max(line["end"], until)
            else:
                self.lines.append({"start": start, "end": until, "text": text})
            last = seg

    @staticmethod
    def _index(pieces):
        chars = [(c, s, e) for text, s, e, _ in pieces for c in plain(text)]
        return "".join(c for c, _, _ in chars), chars

    def find(self, phrase, after=-1.0, before=float("inf")):
        """[(start, end)] of every time the phrase is said, in order."""
        phrase, found = plain(phrase), []
        if not phrase:
            return []
        for text, chars in self._texts:
            at = text.find(phrase)
            while at >= 0:
                s, e = chars[at][1], chars[at + len(phrase) - 1][2]
                if after <= s < before and all(abs(s - f[0]) > 1 for f in found):
                    found.append((s, e))
                at = text.find(phrase, at + len(phrase))
        return sorted(found)

    def similar(self, phrase):
        """The closest thing that is said, to suggest instead of a phrase that is not."""
        phrase = plain(phrase)
        text, chars = self._texts[0]
        n = len(phrase)
        if not n:
            return None
        grams = {phrase[i:i + 2] for i in range(max(1, n - 1))}
        spots = sorted({max(0, m - 1) for g in grams for m in (x.start() for x in re.finditer(re.escape(g), text))})
        score = lambda i: difflib.SequenceMatcher(None, phrase, text[i:i + n]).ratio()
        best = max(spots, key=score, default=None)
        return (text[best:best + n], chars[best][1]) if best is not None and score(best) >= 0.5 else None
