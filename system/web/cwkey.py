"""Morse helpers for the web front panel's "Morse key" card.

`unit_seconds()` / `wpm_estimate()` measure the keying speed of a carrier envelope; the server
always uses them.  `encode()` and `decode()` are a small fallback with the interface of
mods/cw/morse.py (the CW mod's own codec), used only when that file is not there: see `codec()`.

Timing is the standard one: a dit is one unit, a dah three, the gap inside a character one,
between characters three, between words seven; a unit is 1.2 / WPM seconds (PARIS).
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MOD_CODEC = os.path.join(ROOT, "mods", "cw", "morse.py")

CODE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..",
    "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....",
    "7": "--...", "8": "---..", "9": "----.", ".": ".-.-.-", ",": "--..--", "?": "..--..", "/": "-..-.",
    "=": "-...-", "+": ".-.-.", "-": "-....-", "@": ".--.-.", "'": ".----.", "(": "-.--.", ")": "-.--.-",
    ":": "---...", "!": "-.-.--", '"': ".-..-.",
}
LETTER = {v: k for k, v in CODE.items()}


def spans(transitions):
    """[(on, seconds), ...] between consecutive transitions, starting at the first key-down."""
    out, prev = [], None
    for t, on in transitions:
        on = bool(on)
        if prev is None:
            if on:
                prev = (t, on)
            continue
        if on == prev[1]:
            continue
        out.append((prev[1], t - prev[0]))
        prev = (t, on)
    return out


def unit_seconds(transitions):
    """The length of one dit in this keying, or None when it cannot be told (nothing sent, or
    every element the same length with no gap to compare it with)."""
    sp = spans(transitions)
    marks = sorted(d for on, d in sp if on and d > 0)
    gaps = sorted(d for on, d in sp if not on and d > 0)
    if not marks:
        return None

    def low_cluster(v):
        v = [d for d in v if d < 2 * v[0]]
        return v[len(v) // 2]
    short = low_cluster(marks)
    if marks[-1] >= 2 * marks[0]:                   # dits and dahs both present
        if gaps and 0.5 < low_cluster(gaps) / short < 2:
            return (short + low_cluster(gaps)) / 2  # a transmitter that eats the front of each
        return short                                # element lengthens the gaps by as much
    if gaps:
        gap = low_cluster(gaps)
        return gap if gap < 0.6 * short else short if gap < 2 * short else None
    return None


def wpm_estimate(transitions):
    unit = unit_seconds(transitions)
    return None if not unit else round(1.2 / unit, 1)


def encode(text, wpm):
    """[(key_down, seconds), ...] for `text`; characters with no Morse code are skipped."""
    unit = 1.2 / float(wpm)
    out, gap = [], 0
    for ch in text.upper():
        if ch.isspace():
            gap = 7 if out else 0
            continue
        if ch not in CODE:
            continue
        if gap:
            out.append((False, gap * unit))
        for i, e in enumerate(CODE[ch]):
            if i:
                out.append((False, unit))
            out.append((True, unit * (3 if e == "-" else 1)))
        gap = 3
    return out


def decode(transitions, wpm=None):
    """The text keyed by [(seconds, carrier_on), ...]; an unfinished last element is not counted."""
    unit = 1.2 / float(wpm) if wpm else unit_seconds(transitions)
    sp = spans(transitions)
    if not unit:
        marks = [d for on, d in sp if on]
        if not marks:
            return ""
        unit = min(marks)                           # same-length elements, no clue: call them dits
    out, cur = [], ""
    for on, d in sp:
        if on:
            cur += "-" if d >= 2 * unit else "."
        elif d >= 2 * unit:
            out.append(LETTER.get(cur, "?") if cur else "")
            cur = ""
            if d >= 5 * unit:
                out.append(" ")
    if cur:
        out.append(LETTER.get(cur, "?"))
    return "".join(out)


def codec():
    """(encode, decode, where they came from): the CW mod's mods/cw/morse.py when it exists and
    loads, else the fallback above."""
    if os.path.exists(MOD_CODEC):
        try:
            spec = importlib.util.spec_from_file_location("ft5dr_cw_morse", MOD_CODEC)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.encode, mod.decode, "mods/cw/morse.py"
        except Exception as e:
            return encode, decode, f"built-in (mods/cw/morse.py did not load: {e!r})"
    return encode, decode, "built-in"
