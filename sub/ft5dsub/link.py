"""MAIN <-> SUB serial link (SUB's SCI0, 500 000 baud, 8N1): framing and a minimal stand-in for MAIN.

Framing, decoded from the SUB firmware (receiver fff3175e, sender fff323a6); README "link to MAIN":

  MAIN -> SUB   T S Lh Ll Ch Cl  payload...  Dh Dl
      T   message type, F0..FF          S   sub-type
      L   4 + payload length (big-endian)
      C   16-bit sum of the four bytes before it
      D   16-bit sum of every byte before it (header, C and payload)

  SUB -> MAIN   T S Lh Ll Ch Cl  01 0A 00 rT rS  payload...  Dh Dl
      the same, with L = 9 + payload length; rT rS are the type and sub-type of the last MAIN
      message that asked for a reply (payload byte 1, bit 6), otherwise FF FF.
      T = E0 touch, E1 GPS sentence, E2 error/status, E3 acknowledge, FF data-block reply.
      Six 00 bytes follow every frame.

`MainStub` is NOT the MAIN CPU: it sends just enough for the SUB firmware to switch the panel on
and draw the dual-band VFO screen.  The payload layout it uses for F1/00 was found by changing
one payload byte at a time and looking at the picture; only the fields listed in VFO_FIELDS are
understood."""

PAYLOAD_LEN = 290           # the 300-byte message slots of the SUB hold 6 + 290 + checksum bytes


def frame(t, sub, payload=b""):
    """Build a MAIN -> SUB frame."""
    n = 4 + len(payload)
    b = bytes((t, sub, n >> 8, n & 0xFF))
    c = sum(b) & 0xFFFF
    b += bytes((c >> 8, c & 0xFF)) + bytes(payload)
    c = sum(b) & 0xFFFF
    return b + bytes((c >> 8, c & 0xFF))


class Deframer:
    """Splits the SUB's transmit byte stream into (type, subtype, body) frames; body is what
    follows the six header bytes (for SUB frames: 01 0A 00 rT rS + payload)."""

    def __init__(self, on_frame=None):
        self.buf = bytearray()
        self.frames = []
        self.on_frame = on_frame
        self.errors = 0

    def feed(self, byte):
        b = self.buf
        b.append(byte)
        while b:
            if len(b) < 6:
                return
            if b[0] < 0xE0 or (sum(b[:4]) & 0xFFFF) != ((b[4] << 8) | b[5]):
                if b[0]:
                    self.errors += 1
                del b[0]                 # pad byte (the SUB sends six 00 after each frame) or noise
                continue
            total = ((b[2] << 8) | b[3]) + 4
            if len(b) < total:
                return
            ok = (sum(b[:total - 2]) & 0xFFFF) == ((b[total - 2] << 8) | b[total - 1])
            f = (b[0], b[1], bytes(b[6:total - 2]))
            del b[:total]
            if ok:
                self.frames.append(f)
                if self.on_frame:
                    self.on_frame(*f)
            else:
                self.errors += 1


def describe(t, sub, body):
    """One-line description of a SUB -> MAIN frame."""
    p = body[5:]
    if t == 0xE0 and len(p) >= 5:
        return f"touch {'down' if p[0] else 'up'} x={(p[1] << 8) | p[2]} y={(p[3] << 8) | p[4]}"
    if t == 0xE1:
        return "GPS " + p.decode("ascii", "replace").strip()
    if t == 0xE3:
        return f"ack of {body[3]:02X}/{body[4]:02X}"
    if t == 0xE2:
        return "status " + p.hex()
    return f"{t:02X}/{sub:02X} " + body.hex()


def bcd(n, digits=8):
    s = f"{n:0{digits}d}"
    return bytes(int(s[i:i + 2], 16) for i in range(0, digits, 2))


# F1/00 (dual-band VFO screen) payload offsets that are understood (found by experiment, see
# README "display messages").  The band B block repeats the band A block 76 bytes later.
VFO_FIELDS = {
    "flags": 1,          # all message types: bit1 GPS on, bit2 P17, bit3/4 GPS options, bit6 reply wanted
    "operating_band": 3, # 00 = A is the large (operating) band; FF = B large, with a key-lock icon
    "icon_sd": 10,       # 01 = SD card icon in the status bar
    "icon_timer": 11,    # 01 = power/timer icon
    "icon_battery": 12,  # 01 = battery icon
    "a_layout": 26,      # non-zero: smaller frequency digits, TX/RX DG-ID stacked
    "a_freq": 74,        # 4 bytes packed BCD, 10 Hz units: 14 45 20 00 = 144.520 00 MHz
    "a_shift": 78,       # 01 = repeater shift "-" icon
    "a_mute": 80,        # FF = crossed-out marker left of the frequency
    "a_mode": 89,        # 0 DN, 1 DW(?), 3 VW, 4 FM, 5 AM, 6 WFM, 7..10 the same digital modes with the AMS bar
    "a_volume": 90,      # VOL bar length
    "a_smeter": 93,      # S-meter bar length
    "a_dgid_tx": 99,     # digits after "TX"
    "a_dgid_rx": 100,    # digits after "RX"
    "b_freq": 150, "b_mode": 165, "b_volume": 166, "b_smeter": 169, "b_dgid_tx": 175, "b_dgid_rx": 176,
}
MODES = {"DN": 0, "VW": 3, "FM": 4, "AM": 5, "WFM": 6}


def vfo_payload(a_hz=144_520_000, b_hz=433_000_000, a_mode="FM", b_mode="DN", a_s=0x14, b_s=0,
                a_vol=0x10, b_vol=0x10, extra=None):
    """Payload of an F1/00 message.  `extra` maps payload offsets to a byte or bytes."""
    p = bytearray(PAYLOAD_LEN)
    p[12] = 1
    p[74:78] = bcd(a_hz // 10)
    p[150:154] = bcd(b_hz // 10)
    p[89], p[165] = MODES.get(a_mode, a_mode), MODES.get(b_mode, b_mode)
    p[93], p[169] = a_s, b_s
    p[90], p[166] = a_vol, b_vol
    for k, v in (extra or {}).items():
        v = bytes((v,)) if isinstance(v, int) else bytes(v)
        p[k:k + len(v)] = v
    return bytes(p)


class MainStub:
    """Stand-in for the MAIN CPU on the link: display on, then the VFO screen a few times a second."""

    def __init__(self, machine, period=0.2, a_hz=144_520_000, b_hz=433_000_000, verbose=False):
        self.m = machine
        self.period = period
        self.a_hz, self.b_hz = a_hz, b_hz
        self.extra = {}
        self.verbose = verbose
        self.rx = Deframer(self._from_sub)
        self.events = []                 # decoded SUB -> MAIN frames
        machine.sci[0].on_tx = self.rx.feed
        machine.after(0.3, self._start)

    def _from_sub(self, t, sub, body):
        self.events.append((self.m.now, t, sub, body))
        if self.verbose:
            import sys
            print(f"[sub->main {self.m.now:8.3f}] {describe(t, sub, body)}", file=sys.stderr)

    def send(self, t, sub, payload=b""):
        self.m.sci[0].rx(frame(t, sub, payload))

    def _start(self):
        self.send(0xF0, 0x01)            # panel on (controller command 29h)
        self.m.after(0.05, self._tick)

    def _tick(self):
        self.send(0xF1, 0x00, vfo_payload(self.a_hz, self.b_hz, extra=self.extra))
        self.m.after(self.period, self._tick)
