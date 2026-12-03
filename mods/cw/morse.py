"""Morse code: text -> key timing, and carrier (or tone) transitions -> text.

    encode(text, wpm)            -> [(key_down: bool, seconds: float), ...]
    decode(transitions, wpm=None) -> str
    elements(transitions)         -> [(t_on, on_seconds, gap_seconds_after or None), ...]
    estimate_dit(transitions)     -> seconds (or None)

`transitions` is what system/rfmodel.py's RfModel.tx_envelope() returns: a list of
(virtual_time_seconds, on) pairs, each a change of the carrier.  Timing is the standard
"PARIS" one: dit = 1.2 / wpm seconds, dah = 3 dits, space inside a character 1 dit, between
characters 3 dits, between words 7 dits.  Pure Python, no dependencies.
"""

CODE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....",
    "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.",
    "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....",
    "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "/": "-..-.", "=": "-...-", "+": ".-.-.",
    "-": "-....-", "@": ".--.-.", "'": ".----.", "(": "-.--.", ")": "-.--.-", ":": "---...",
    '"': ".-..-.", "!": "-.-.--",
}
TEXT = {v: k for k, v in CODE.items()}


def dit_seconds(wpm):
    return 1.2 / wpm


def encode(text, wpm):
    """Key timing for `text`: a list of (key_down, seconds), starting with a key-down and ending
    with one (no trailing space).  Unknown characters are skipped; any whitespace is a word space."""
    dit = dit_seconds(wpm)
    out = []

    def gap(units):
        if out and not out[-1][0]:
            out[-1] = (False, max(out[-1][1], units * dit))
        elif out:
            out.append((False, units * dit))

    for word in text.upper().split():
        gap(7)
        for ch in word:
            code = CODE.get(ch)
            if not code:
                continue
            gap(3)
            for i, e in enumerate(code):
                if i:
                    out.append((False, dit))
                out.append((True, dit * (3 if e == "-" else 1)))
    while out and not out[-1][0]:
        out.pop()
    return out


def elements(transitions):
    """[(t_on, on_seconds, gap_seconds or None)] from (time, on) transitions.  Repeated states
    are ignored; an element still on at the end of the list is dropped."""
    out, t_on, last = [], None, None
    for t, on in transitions:
        on = bool(on)
        if on == last:
            continue
        last = on
        if on:
            if out and out[-1][2] is None:
                out[-1] = (out[-1][0], out[-1][1], t - (out[-1][0] + out[-1][1]))
            t_on = t
        elif t_on is not None:
            out.append((t_on, t - t_on, None))
            t_on = None
    return out


def estimate_dit(transitions):
    """Dit length in seconds from the on-times alone (two-cluster split), or None if no elements."""
    on = sorted(e[1] for e in elements(transitions))
    if not on:
        return None
    if len(on) == 1 or on[-1] < 1.7 * on[0]:
        # one kind of element only: dits or dahs?  Use the gaps: the shortest gap is one dit.
        gaps = sorted(e[2] for e in elements(transitions) if e[2] is not None)
        mid = on[len(on) // 2]
        if gaps and mid > 2 * gaps[0]:
            return mid / 3
        return mid
    # split at the largest ratio between neighbours, then refine the two means
    k = max(range(1, len(on)), key=lambda i: on[i] / max(on[i - 1], 1e-9))
    lo, hi = on[:k], on[k:]
    for _ in range(4):
        a, b = sum(lo) / len(lo), sum(hi) / len(hi)
        thr = (a * b) ** 0.5 if b < 2 * a else 2 * a
        lo2, hi2 = [x for x in on if x < thr], [x for x in on if x >= thr]
        if not lo2 or not hi2 or (lo2, hi2) == (lo, hi):
            break
        lo, hi = lo2, hi2
    a, b = sum(lo) / len(lo), sum(hi) / len(hi)
    return (a * len(lo) + b / 3 * len(hi)) / len(on)


def decode(transitions, wpm=None):
    """Text sent by the keyed carrier.  wpm=None estimates the speed from the elements.
    Unknown characters decode as '#'."""
    els = elements(transitions)
    if not els:
        return ""
    dit = dit_seconds(wpm) if wpm else estimate_dit(transitions)
    text, cur = [], ""
    for t, on, gap in els:
        cur += "-" if on >= 2 * dit else "."
        if gap is None or gap >= 2 * dit:
            text.append(TEXT.get(cur, "#"))
            cur = ""
            if gap is not None and gap >= 5 * dit:
                text.append(" ")
    return "".join(text)


def to_transitions(keying, t0=0.0):
    """encode() output -> (time, on) transitions, for tests."""
    out, t = [], t0
    for down, sec in keying:
        out.append((t, bool(down)))
        t += sec
    out.append((t, False))
    return out


if __name__ == "__main__":
    for w in (12, 20, 35):
        for s in ("CQ CQ DE N0CALL K", "PARIS", "E", "TEST", "5NN TU"):
            got = decode(to_transitions(encode(s, w)))
            assert got == s, (w, s, got)
            assert decode(to_transitions(encode(s, w)), wpm=w) == s
    print("morse.py self-test ok")
