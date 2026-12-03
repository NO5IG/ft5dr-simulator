def frame(t, sub, payload=b''):
    """MAIN->SUB frame: type, subtype, len16 (4+payload), sum16 of those 4, payload, sum16 of all before."""
    n = 4 + len(payload)
    h = bytes([t, sub, n >> 8, n & 255])
    c = sum(h) & 0xffff
    b = h + bytes([c >> 8, c & 255]) + bytes(payload)
    c = sum(b) & 0xffff
    return b + bytes([c >> 8, c & 255])
