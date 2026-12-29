"""When each transcribed word is heard in the published episode."""

from autocut import aired, audio, truth, units

LEVEL_RATE = 16000  # as scripts/lib/local-summary measures them
SILENCE = -100.0    # dB; the same as there, for a track that is shorter than the other


def _number(heard, levels):
    """Give every word the number of its line in the summary's transcript, which corrections refer to."""
    turns = aired.turns(heard, aired.speakers(heard, levels))
    left, n = 0, -1
    for w in heard:
        size = len("".join(w["text"].split()))
        while left <= 0 and n + 1 < len(turns):
            n += 1
            left = len("".join(turns[n]["text"].split()))
        w["line"] = n
        left -= size
    return heard


def words(raw_words, mix_path, track_paths, cache_file=None):
    """([word with `at`, `until` and `line`], alignment), times in episode seconds."""
    found = truth.recover(mix_path, track_paths, cache_file)
    levels = audio.same_length(units.relative_pair(
        [audio.envelope(audio.load(p, LEVEL_RATE), LEVEL_RATE) for p in track_paths]), SILENCE)
    heard = aired.select(raw_words, found["pieces"], found["starts"])
    return [w | {"until": round(w["at"] + min(1.0, max(0.05, w["end"] - w["start"])), 2)}
            for w in _number(heard, levels)], found
