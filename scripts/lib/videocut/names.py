"""File names in what Claude is asked and answers.

macOS may keep the voiced marks of kana as characters of their own (NFD), while Claude
answers with composed ones (NFC). Files are always opened by the name they have on disk.
"""

import unicodedata


def plain(name):
    return unicodedata.normalize("NFC", name)


def real(answers, names):
    """The answers with `file` as on disk; those about files that are not among `names` are left out."""
    known = {plain(n): n for n in names}
    return [a | {"file": known[plain(a["file"])]} for a in answers if plain(a["file"]) in known]
