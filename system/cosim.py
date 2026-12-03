#!/usr/bin/env python3
"""MAIN and SUB firmware running together on one virtual clock.

    cosim.py [SECONDS] [--screenshot out.png] [--fresh]

MAIN SCI6 <-> SUB SCI0, 500 000 baud.  First cut: no RF, no audio.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "main"))
sys.path.insert(0, os.path.join(ROOT, "sub"))
from ft5dmain.machine import Machine as Main          # noqa: E402
from ft5dsub.machine import Machine as Sub            # noqa: E402
from ft5dmain.board import Board                      # noqa: E402

# Front-panel name -> MAIN input (ft5dmain.board).  Found by pressing each
# input with both firmwares running and watching the screen; "?" marks the
# ones not yet confirmed that way.
KEYMAP = {
    "F_MENU": "PD6",
    "A_B": "PD0", "BAND": "PD1", "GM_X": "PD2", "V_M": "PD3", "PMG": "PD4", "BACK": "PD5",   # ?
    "PTT": "PF7",
    "MONI": "PF5", "SQL": "PF4",                                                            # ?
}
KNOBMAP = {"DIAL": ("dial", 1), "VOL": ("knob2", 1)}                                          # ? direction

SLICE = 50e-6          # seconds of virtual time each CPU runs before the other catches up


class Radio:
    """The two processors, linked, behind the interface system/web/server.py drives."""

    KEYS = ("PTT", "MONI", "SQL", "POWER", "F_MENU", "A_B", "BAND", "GM_X", "V_M", "PMG", "BACK")
    KNOBS = ("DIAL", "VOL")
    AUDIO_RATE = 16000

    def __init__(self, nvram=None, log=False):
        if nvram is None:
            # The settings EEPROM lives in state/ (not tracked); a blank one makes the
            # firmware write its defaults and ask for a call sign, as a new radio does.
            # In a checkout that is ./state; installed (read-only tree), the user's state directory.
            d = os.path.join(ROOT, "state")
            if not os.access(ROOT, os.W_OK):
                d = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "ft5dr-sim")
            os.makedirs(d, exist_ok=True)
            nvram = os.path.join(d, "nvram.bin")
        self.main = Main(nvram=nvram)
        self.sub = Sub()
        self._saved = 0.0
        self.board = Board(self.main)
        self.now = 0.0
        self.log = [] if log else None           # (time, 'M>S' | 'S>M', byte)
        self.main.sci[6].on_tx = self._m2s
        self.sub.sci[0].on_tx = self._s2m
        self.main.sci[4].on_tx = self._data_tx
        self._data = bytearray()                 # DATA-jack serial output not yet collected
        self._edges = []                         # encoder edges waiting: (knob, direction)
        self._edge_at = 0.0
        self._audio_t = 0.0
        self.signals = []
        self.antenna = {"A": 0.0, "B": 0.0}
        self.battery = True

    def _m2s(self, b):
        if self.log is not None:
            self.log.append((self.now, "M>S", b))
        self.sub.sci[0].rx(b)

    def _s2m(self, b):
        if self.log is not None:
            self.log.append((self.now, "S>M", b))
        self.main.sci[6].feed(b)

    def _data_tx(self, b):
        self._data.append(b)

    def _encoders(self):
        """One phase-A edge per 30 ms: the firmware's handlers ignore edges for 20 ms after one."""
        if self._edges and self.now >= self._edge_at:
            knob, d = self._edges.pop(0)
            irq, (port, bit) = __import__("ft5dmain.board", fromlist=["ENCODERS"]).ENCODERS[knob]
            m = self.main
            a = m.irq_pins >> irq & 1
            m.set_pin(port, bit, (not a) if d > 0 else a)
            m.irq_pin(irq, not a)
            self._edge_at = self.now + 0.03

    def step(self, seconds):
        end = self.now + seconds
        main, sub = self.main, self.sub
        if not self.battery:
            self.now = end
            return None
        while self.now < end:
            self.now += SLICE
            if self._edges:
                self._encoders()
            while main.now < self.now and not main.stopped:
                main.step()
            while sub.now < self.now and not sub.stopped:
                sub.step()
        if self.now - self._saved > 1.0:
            self._saved = self.now
            main.save_nvram()
        if main.stopped:
            return f"MAIN CPU stopped: {main.stopped}"
        if sub.stopped:
            return f"SUB CPU stopped: {sub.stopped}"
        return None

    # ---- controls -----------------------------------------------------
    def power_key(self, down):
        self.main.power_key(down)

    def key(self, name, down):
        if name == "POWER":
            self.main.power_key(down)
        elif name in KEYMAP:
            self.board.key(KEYMAP[name], down)

    def touch(self, x, y, down):
        if down:
            self.sub.touch(x, y)
        else:
            self.sub.release()

    def turn(self, knob, clicks):
        name, sign = KNOBMAP[knob]
        self._edges += [(name, sign if clicks > 0 else -sign)] * abs(clicks)

    def power(self, on):
        self.battery = bool(on)

    def reset(self):
        # TODO: restart both CPUs; for now the processors only start once per process.
        self.battery = True

    # ---- outputs ------------------------------------------------------
    def lcd_rgb(self):
        return self.sub.lcd.rgb().tobytes()

    def leds(self):
        return {"BUSY_A": (0, 0, 0), "BUSY_B": (0, 0, 0), "STROBE": (0, 0, 0)}

    def audio_out(self, n):
        k = min(n, int((self.now - self._audio_t) * self.AUDIO_RATE))
        self._audio_t += k / self.AUDIO_RATE
        return bytes(2 * k)                      # no audio chain yet: silence, in step with time

    def mic_in(self, samples):
        pass

    def set_signals(self, signals):
        self.signals = list(signals)

    def set_antenna(self, band, loss_db):
        self.antenna[band] = loss_db

    def tx_state(self):
        return {"tx": False}

    def status(self):
        return {"on": bool(self.board.power_hold) and self.battery,
                "backlight": 1.0 if self.sub.lcd.display_on else 0.0,
                "note": "real MAIN and SUB firmware; RF and audio not connected yet"}

    def serial_out(self):
        out, self._data = bytes(self._data), bytearray()
        return out

    def serial_in(self, data):
        self.main.sci[4].feed(bytes(data))

    def insert_sd(self, path):
        pass


def frames(log):
    """Group the byte log into bursts per direction."""
    out, cur = [], None
    for t, d, b in log:
        if cur and cur[1] == d and t - cur[3] < 3e-3:
            cur[2].append(b)
            cur[3] = t
        else:
            cur = [t, d, bytearray([b]), t]
            out.append(cur)
    return [(t, d, bytes(buf)) for t, d, buf, _ in out]


if __name__ == "__main__":
    import time
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    secs = float(args[0]) if args else 8
    r = Radio(nvram=b"" if "--fresh" in sys.argv else None, log=True)
    t0 = time.time()
    r.step(1.0)
    r.power_key(True); r.step(1.5); r.power_key(False)
    why = r.step(secs)
    print(f"ran {r.now:.1f} virtual s in {time.time() - t0:.1f} s; stopped={why}")
    for t, d, buf in frames(r.log)[:80]:
        print(f"[{t:9.4f}] {d} [{len(buf)}] {buf[:48].hex(' ')}{' ...' if len(buf) > 48 else ''}")
    print("bursts:", len(frames(r.log)))
    if "--screenshot" in sys.argv:
        out = sys.argv[sys.argv.index("--screenshot") + 1]
        r.sub.lcd.save(out, scale=2)
        print("screenshot ->", out)
