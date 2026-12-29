"""Write an FCPXML 1.9 timeline that Logic Pro imports as regions on two tracks.

One gap spans the whole edit and every region hangs off it: track 1 on lane -1,
track 2 on lane -2. Regions point into the untouched raw files, so an edge can
be dragged in Logic to bring cut audio back.
"""

from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import quoteattr

RATE = 44100
UNIT = 441  # regions sit on a 10 ms grid


def keeps(cuts, total_units):
    """Complement of the cuts, as (start, end) in UNITs."""
    out, pos = [], 0
    for a, b in sorted((round(c["start"] * RATE / UNIT), round(c["end"] * RATE / UNIT)) for c in cuts):
        a, b = max(a, pos), min(b, total_units)
        if b <= a:
            continue
        if a > pos:
            out.append((pos, a))
        pos = b
    if pos < total_units:
        out.append((pos, total_units))
    return out


def render(name, tracks, samples, cuts):
    """`tracks` is [(track name, absolute path)], all `samples` long at 44.1 kHz."""
    t = lambda units: f"{units * UNIT}/{RATE}s"
    regions = keeps(cuts, samples // UNIT)
    length = t(sum(b - a for a, b in regions))

    assets = "".join(
        f'<asset id="a{i}" name={quoteattr(track)} start="0s" duration="{samples}/{RATE}s" hasAudio="1" '
        f'audioSources="1" audioChannels="1" audioRate="{RATE}">'
        f'<media-rep kind="original-media" src={quoteattr("file://" + quote(str(Path(path))))}/></asset>\n'
        for i, (track, path) in enumerate(tracks, 1))
    clips, pos = [], 0
    for a, b in regions:
        for i, (track, _) in enumerate(tracks, 1):
            clips.append(f'<asset-clip ref="a{i}" lane="-{i}" name={quoteattr(track)} offset="{t(pos)}" '
                         f'start="{t(a)}" duration="{t(b - a)}" audioRole={quoteattr("dialogue." + track)}/>\n')
        pos += b - a
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9"><resources>'
        '<format id="r1" frameDuration="100/3000s" width="1920" height="1080"/>\n' + assets +
        f'</resources><library><event name="autocut"><project name={quoteattr(name)}>'
        f'<sequence format="r1" duration="{length}" tcStart="0s" audioLayout="stereo" audioRate="44.1k">'
        f'<spine><gap name="Gap" offset="0s" start="0s" duration="{length}">\n' + "".join(clips) +
        '</gap></spine></sequence></project></event></library></fcpxml>\n')
