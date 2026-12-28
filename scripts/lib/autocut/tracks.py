"""Locate the two raw microphone tracks of an episode in its Logic Pro project."""

import re
import sys

SPEAKERS = ("katsuma", "kotsuru")


def find_tracks(project, take):
    """The raw pair is '<speaker> #NN.aif'; '<speaker>#NN.aif' (no space) is a leftover."""
    folder = project / "Media" / "Audio Files"
    takes = [{int(m[1]): p for p in folder.glob(f"{s} #*.aif")
              if (m := re.fullmatch(rf"{s} #(\d+)\.aif", p.name))} for s in SPEAKERS]
    common = sorted(set(takes[0]) & set(takes[1]))
    if not common:
        sys.exit(f"No raw tracks '{SPEAKERS[0]} #NN.aif' and '{SPEAKERS[1]} #NN.aif' in {folder}")
    if take is None and len(common) != 1:
        sys.exit(f"Found takes {common} in {folder}; choose one with --take N")
    take = common[0] if take is None else take
    if take not in common:
        sys.exit(f"No take {take} in {folder}; found {common}")
    return [takes[0][take], takes[1][take]], take
