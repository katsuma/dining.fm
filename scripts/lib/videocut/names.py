"""File names in what Claude is asked and answers, and of files made from others.

macOS may keep the voiced marks of kana as characters of their own (NFD), while Claude
answers with composed ones (NFC). Files are always opened by the name they have on disk.
"""

import hashlib
import unicodedata

MOST = 250  # UTF-16 units in a file name; macOS takes 255, and a file in the making may have a longer suffix


def plain(name):
    return unicodedata.normalize("NFC", name)


def real(answers, names):
    """The answers with `file` as on disk; those about files that are not among `names` are left out."""
    known = {plain(n): n for n in names}
    return [a | {"file": known[plain(a["file"])]} for a in answers if plain(a["file"]) in known]


def fitted(stem, rest):
    """`stem` + `rest` as a file name; a stem that is too long for one is cut and told apart by a hash."""
    room = MOST - _units(rest)
    if _units(stem) <= room:
        return stem + rest
    key = " " + hashlib.sha256(stem.encode()).hexdigest()[:8]
    return stem.encode("utf-16-le")[:2 * (room - len(key))].decode("utf-16-le", "ignore") + key + rest


def _units(text):
    return len(text.encode("utf-16-le")) // 2
