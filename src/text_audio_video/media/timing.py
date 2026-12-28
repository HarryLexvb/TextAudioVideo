"""Word-to-line alignment and reading-rate timing, unchanged from legacy."""
import re
import difflib
from ..config import WPM

def _normalize(w: str) -> str:
    return re.sub(r'[^a-záéíóúüñ0-9]', '', w.lower())

def align_to_lines(content_lines: list, wh_words: list) -> list:
    our_flat = []
    for li, line in enumerate(content_lines):
        for w in line.split():
            n = _normalize(w)
            if n:
                our_flat.append((n, li))

    wh_flat = []
    for ww in wh_words:
        n = _normalize(ww["word"])
        if n:
            wh_flat.append((n, ww["start"]))

    if not our_flat or not wh_flat:
        end_t = wh_words[-1]["end"] if wh_words else 10.0
        n     = len(content_lines)
        step  = end_t / max(n, 1)
        return [i * step for i in range(n)]

    sm = difflib.SequenceMatcher(
        None,
        [x[0] for x in our_flat],
        [x[0] for x in wh_flat],
        autojunk=False,
    )
    word_t = {}
    for a, b, sz in sm.get_matching_blocks():
        for i in range(sz):
            word_t[a + i] = wh_flat[b + i][1]

    line_t = {}
    for wi, (_, li) in enumerate(our_flat):
        if li not in line_t and wi in word_t:
            line_t[li] = word_t[wi]

    end_t = wh_words[-1]["end"] if wh_words else 0.0
    arr   = [line_t.get(i) for i in range(len(content_lines))]
    arr   = _fill_none_gaps(arr, fallback=end_t)

    for i in range(1, len(arr)):
        if arr[i] < arr[i - 1]:
            arr[i] = arr[i - 1]

    return arr

def _fill_none_gaps(arr: list, fallback: float) -> list:
    out = list(arr)
    n   = len(out)

    first = next((i for i, v in enumerate(out) if v is not None), None)
    if first is None:
        step = fallback / max(n, 1)
        return [i * step for i in range(n)]

    for i in range(first):
        out[i] = out[first]

    last = next((i for i, v in reversed(list(enumerate(out))) if v is not None), None)
    for i in range(last + 1, n):
        out[i] = fallback

    i = 0
    while i < n:
        if out[i] is None:
            j = i + 1
            while j < n and out[j] is None:
                j += 1
            t0 = out[i - 1]
            t1 = out[j] if j < n else fallback
            for k in range(i, j):
                frac   = (k - i + 1) / (j - i + 1)
                out[k] = t0 + frac * (t1 - t0)
            i = j
        else:
            i += 1
    return out

def estimate_timestamps(content_lines: list, wpm: float = WPM) -> list:
    spm = wpm / 60.0
    t   = 1.5
    arr = []
    for line in content_lines:
        arr.append(t)
        t += max(1, len(line.split())) / spm
    return arr
