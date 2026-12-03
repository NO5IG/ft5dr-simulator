"""A stand-in for the FT5DR co-simulation, for developing the web front panel.

`FakeRadio` implements the interface documented at the top of
system/web/server.py (`RadioAPI`) with a small behavioural model instead of the
radio's firmware: two receivers (A and B band) tuned with the DIAL knob, a
squelch that opens on a bench signal near the tuned frequency and plays its
modulation as audio, a transmitter keyed by PTT that reports what the
microphone is doing, and a 320x240 screen that shows the state, the keys held
and the touch point.  Nothing here is taken from the firmware; it exists so
that every control on the page has a visible or audible effect.

    nix develop -c python3 system/web/server.py --fake
"""
import math
import os
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

KEYS = ("PTT", "MONI", "SQL", "POWER", "F_MENU", "A_B", "BAND", "GM_X", "V_M", "PMG", "BACK")
KNOBS = ("DIAL", "VOL")
JACKS = ("KEY", "PADDLE_DIT", "PADDLE_DAH")
HOLD = 1.0                      # seconds: "press and hold for over one second"
MODES = ("AMS", "DN", "FM", "AM")
BAND_STARTS = {"A": (145.000e6, 433.000e6, 118.000e6, 88.000e6, 0.999e6),
               "B": (433.000e6, 145.000e6, 118.000e6)}
SQUELCH_DBM = -120.0            # weakest signal that opens the squelch
CHANNEL_HZ = 7500.0             # how far off tune a signal is still heard


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:               # Pillow older than 10.1
        return ImageFont.load_default()


def _amateur(hz):
    return 144e6 <= hz <= 148e6 or 430e6 <= hz <= 450e6


class _Band:
    def __init__(self, name):
        self.name = name
        self.index = 0
        self.hz = BAND_STARTS[name][0]
        self.mode = "AMS"
        self.vol = 12               # 0..31
        self.sql = 1                # 0..15
        self.loss_db = 0.0          # None: nothing connected to this receiver
        self.busy = None            # the signal being received, or None
        self.level = 0              # S-meter, 0..10
        self.phase = 0.0            # audio oscillator phase, radians
        self.pos = 0                # sample position in a played file

    def step_hz(self):
        return 9e3 if self.hz < 1.8e6 else 100e3 if 76e6 <= self.hz < 108e6 else 12.5e3 if self.hz < 300e6 else 25e3


class FakeRadio:
    LCD_W, LCD_H = 320, 240
    AUDIO_RATE = 16000
    KEYS = KEYS
    KNOBS = KNOBS
    JACKS = JACKS
    BANDS = ("A", "B")

    def __init__(self):
        self.now = 0.0
        self.battery = True
        self.on = False
        self.sd = None
        self.signals = []
        self._files = {}
        self._rng = np.random.default_rng(5)
        self._serial = bytearray()
        self._audio = bytearray()
        self._frac = 0.0
        self._env = []                      # (time, carrier on) transitions not yet collected
        self._carrier = False
        self._boot()

    def _boot(self):
        """State of a radio that has just had its battery fitted."""
        self.on = False
        self.on_at = None
        self.keys = {}                      # name -> time it went down
        self.jacks = {name: False for name in JACKS}
        self.held = set()                   # keys whose hold action has fired
        self.touch_at = None                # (x, y) while the screen is touched
        self.last_touch = None
        self.bands = {"A": _Band("A"), "B": _Band("B")}
        self.op = "A"
        self.dual = True
        self.lock = False
        self.sql_adjust = 0.0               # time until which VOL sets the squelch
        self.screen = "main"                # main / fmenu / setup
        self.message = ("", 0.0)
        self.events = 0
        self.mic_peak = 0.0
        self.mic_tone = None
        self._mic = np.zeros(0)
        self._tx = False
        self._dirty = True
        self._frame = b"\0" * (self.LCD_W * self.LCD_H * 3)
        self._drawn = None

    # ---- power -----------------------------------------------------------
    def power(self, on):
        on = bool(on)
        if on and not self.battery:
            self._boot()
        self.battery = on
        if not on:
            self._boot()
        self._say(f"battery {'fitted' if on else 'removed'}")

    def erase_settings(self):
        self._say("settings erased")

    def reset(self):
        self._boot()
        self._say("reset")

    def _switch(self, on):
        self.on = on
        self.on_at = self.now if on else None
        self.screen = "main"
        self._dirty = True
        if on:
            combo = set(self.keys) - {"POWER"}
            names = {frozenset(("F_MENU", "A_B", "BAND")): "ALL RESET ?",
                     frozenset(("F_MENU", "A_B")): "SETUP MENU RESET ?",
                     frozenset(("F_MENU",)): "CLONE",
                     frozenset(("V_M",)): "M-ONLY"}
            text = names.get(frozenset(combo), "")
            self.message = (text, self.now + (1e9 if text and text != "M-ONLY" else 3.0))
            self._say("power on" + (f" with {'+'.join(sorted(combo))}: {text}" if combo else ""))
        else:
            self._say("power off")

    # ---- inputs ----------------------------------------------------------
    def key(self, name, down):
        if name not in KEYS:
            raise KeyError(name)
        if not self.battery:
            return
        self.events += 1
        self._dirty = True
        if down:
            if name not in self.keys:
                self.keys[name] = self.now
            self._key_carrier()
            return
        t0 = self.keys.pop(name, None)
        self._key_carrier()
        was_held = name in self.held
        self.held.discard(name)
        if t0 is None or was_held or not self.on:
            return
        self._press(name)

    def jack(self, name, closed):
        """A contact on a jack.  "KEY" and "PADDLE_DIT" close the PTT line, as on the radio, and
        so key the fake transmitter's carrier directly (there is no keyer here); "PADDLE_DAH"
        is only shown."""
        if name not in self.jacks:
            raise KeyError(name)
        if not self.battery:
            return
        self.jacks[name] = bool(closed)
        self._dirty = True
        self._key_carrier()

    def _ptt(self):
        return "PTT" in self.keys or self.jacks["KEY"] or self.jacks["PADDLE_DIT"]

    def _key_carrier(self):
        """Note the carrier's transitions at the moment an input changes."""
        self._tx = bool(self.on and self._ptt() and _amateur(self.bands[self.op].hz))
        if self._tx != self._carrier:
            self._carrier = self._tx
            self._env.append((self.now, self._tx))
            del self._env[:-20000]

    def tx_envelope(self):
        """Remove and return the carrier's transitions since the last call: (time, on) pairs."""
        out, self._env = self._env, []
        return out

    def _press(self, name):
        """A short press, acted on at release."""
        b = self.bands[self.op]
        if name == "POWER":
            self.lock = not self.lock
            self.message = ("LOCK" if self.lock else "UNLOCK", self.now + 1.0)
        elif name == "SQL":
            self.sql_adjust = 0.0 if self.now < self.sql_adjust else self.now + 3.0
        elif name in ("PTT", "MONI"):
            if name == "PTT" and self.screen != "main":
                self.screen = "main"
        elif self.lock:
            self.message = ("LOCK", self.now + 1.0)
        elif name == "F_MENU":
            self.screen = "main" if self.screen == "fmenu" else "fmenu"
        elif name == "BACK":
            self.screen = "main"
            self.message = ("", 0.0)
        elif name == "A_B":
            self.op = "B" if self.op == "A" else "A"
        elif name == "BAND":
            starts = BAND_STARTS[b.name]
            b.index = (b.index + (-1 if self.screen == "fmenu" else 1)) % len(starts)
            b.hz = starts[b.index]
        else:
            self.message = ({"GM_X": "GM", "V_M": "V/M", "PMG": "PMG"}[name], self.now + 1.0)
        self._say(f"key {name}")

    def _hold(self, name):
        """A press held for over a second, acted on while still down."""
        if name == "POWER":
            return self._switch(not self.on)
        if not self.on or name in ("PTT", "MONI", "SQL"):
            return
        if name == "F_MENU":
            self.screen = "setup"
        elif name == "A_B":
            self.dual = not self.dual
        else:
            self.message = ({"GM_X": "WIRES-X", "V_M": "MEMORY WRITE", "PMG": "PMG WRITE"}.get(name, ""),
                            self.now + 1.5)
        self._say(f"key {name} held")

    def touch(self, x, y, down):
        if not self.on:
            return
        x, y = max(0, min(self.LCD_W - 1, int(x))), max(0, min(self.LCD_H - 1, int(y)))
        self.events += 1
        self._dirty = True
        if down:
            if self.touch_at is None:
                self._say(f"touch {x},{y}")
                self._touched(x, y)
            self.touch_at = self.last_touch = (x, y)
        else:
            self.touch_at = None

    def _touched(self, x, y):
        if self.screen != "main":
            return
        if y >= 196:
            if x >= 214:
                b = self.bands[self.op]
                b.mode = MODES[(MODES.index(b.mode) + 1) % len(MODES)]
            else:
                self.message = ("M>V" if x < 107 else "TX AUTO", self.now + 1.0)
        elif self.dual and 24 <= y < 196:
            self.op = "A" if y < 110 else "B"

    def turn(self, knob, clicks):
        if knob not in KNOBS:
            raise KeyError(knob)
        clicks = int(clicks)
        if not self.on or not clicks:
            return
        self.events += 1
        self._dirty = True
        b = self.bands[self.op]
        if knob == "VOL":
            if self.now < self.sql_adjust:
                b.sql = max(0, min(15, b.sql + clicks))
                self.sql_adjust = self.now + 3.0
            else:
                b.vol = max(0, min(31, b.vol + clicks))
        elif self.lock:
            self.message = ("LOCK", self.now + 1.0)
        else:
            step = 1e6 if self.screen == "fmenu" else b.step_hz()
            lo, hi = (0.52e6, 999.995e6) if b.name == "A" else (108e6, 579.995e6)
            b.hz = max(lo, min(hi, b.hz + clicks * step))

    def set_signals(self, signals):
        self.signals = [dict(s) for s in signals]

    def set_antenna(self, band, loss_db):
        self.bands[band].loss_db = None if loss_db is None else float(loss_db)

    def insert_sd(self, path):
        self.sd = path or None
        self._dirty = True
        self._say(f"microSD {'inserted: ' + path if path else 'removed'}")

    def serial_in(self, data):
        self._serial += b"echo: " + bytes(data)

    def serial_out(self):
        out = bytes(self._serial)
        self._serial.clear()
        return out

    def _say(self, text):
        self._serial += f"[{self.now:8.2f}] {text}\r\n".encode()

    # ---- time ------------------------------------------------------------
    def step(self, seconds):
        self.now += seconds
        if self.battery:
            for name, t0 in list(self.keys.items()):
                if name not in self.held and self.now - t0 >= HOLD:
                    self.held.add(name)
                    self._hold(name)
                    self._dirty = True
        n = self._frac + seconds * self.AUDIO_RATE
        count = int(n)
        self._frac = n - count
        self._key_carrier()
        if self.on and self._ptt() and not self._tx and self.message[0] != "TX INHIBIT":
            self.message = ("TX INHIBIT", self.now + 1.0)
            self._dirty = True
        out = np.zeros(count)
        for b in self.bands.values():
            v = self._receive(b, count)
            if self.on and not self._tx and (self.dual or b.name == self.op):
                out += v * (b.vol / 31.0)
        self._audio += np.clip(out, -32767, 32767).astype("<i2").tobytes()
        del self._audio[:-2 * self.AUDIO_RATE * 10]
        if self.message[0] and self.now > self.message[1]:
            self.message = ("", 0.0)
            self._dirty = True
        return None

    def _receive(self, b, count):
        """`count` samples of what receiver `b` demodulates (before the volume)."""
        best, level = None, -999.0
        if b.loss_db is not None:
            for s in self.signals:
                dbm = float(s.get("dbm", -200)) - b.loss_db
                if abs(float(s.get("hz", 0)) - b.hz) <= CHANNEL_HZ and dbm > level:
                    best, level = s, dbm
        open_ = best is not None and level >= SQUELCH_DBM + 2 * (b.sql - 1)
        meter = max(0, min(10, int((level + 125) / 6))) if best else 0
        if (b.busy is not None) != open_ or meter != b.level:
            self._dirty = True
        b.busy, b.level = (best if open_ else None), meter
        moni = "MONI" in self.keys and b.name == self.op
        if not count:
            return np.zeros(0)
        if not open_:
            return self._rng.normal(0, 2500, count) if moni else np.zeros(count)
        mod = best.get("mod", "none")
        digital = mod == "c4fm"
        if digital and b.mode == "FM":
            return self._rng.normal(0, 5000, count)          # C4FM through an FM discriminator
        if mod == "file":
            pcm = self._file(best.get("file", ""))
            if pcm is not None and len(pcm):
                idx = (b.pos + np.arange(count)) % len(pcm)
                b.pos = int((b.pos + count) % len(pcm))
                return pcm[idx].astype(float)
            mod = "fm"
        am_rx = b.mode == "AM" or (b.mode == "AMS" and (b.hz < 30e6 or 108e6 <= b.hz < 137e6))
        if mod == "none" or (not digital and (mod == "am") != am_rx):
            return np.zeros(count)                            # a plain carrier, or the wrong detector
        hz = float(best.get("tone_hz", 1000.0))
        if digital:                                           # placeholder for decoded C4FM voice
            hz = 440.0 if int(self.now * 4) % 2 else 660.0
        amp = 9000.0
        if mod == "fm":
            amp *= min(1.0, float(best.get("dev_hz", 3000.0)) / 5000.0) * 1.6
        elif mod == "am":
            amp *= min(1.0, float(best.get("depth", 0.5))) * 1.6
        w = 2 * math.pi * hz / self.AUDIO_RATE
        v = amp * np.sin(b.phase + w * np.arange(count))
        b.phase = (b.phase + w * count) % (2 * math.pi)
        return v

    def _file(self, path):
        """A WAV file as float samples at AUDIO_RATE, or None."""
        if path not in self._files:
            pcm = None
            try:
                with wave.open(os.path.expanduser(path), "rb") as w:
                    if w.getsampwidth() == 2:
                        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float)
                        raw = raw.reshape(-1, w.getnchannels()).mean(axis=1)
                        n = int(len(raw) * self.AUDIO_RATE / w.getframerate())
                        pcm = np.interp(np.arange(n) * w.getframerate() / self.AUDIO_RATE, np.arange(len(raw)), raw)
            except (OSError, wave.Error, EOFError, ValueError):
                pass
            self._files[path] = pcm
        return self._files[path]

    # ---- audio -----------------------------------------------------------
    def audio_out(self, n):
        out = bytes(self._audio[:2 * n])
        del self._audio[:2 * n]
        return out

    def mic_in(self, samples):
        v = np.frombuffer(bytes(samples[:len(samples) // 2 * 2]), dtype="<i2").astype(float)
        if not len(v) or not self._tx:
            self.mic_peak, self.mic_tone, self._mic = 0.0, None, np.zeros(0)
            return
        self.mic_peak = max(float(np.abs(v).max()), self.mic_peak * 0.8)
        v = self._mic = np.concatenate((self._mic, v))[-self.AUDIO_RATE // 4:]     # the last quarter second
        peak = float(np.abs(v).max())
        crossings = int(np.count_nonzero(np.signbit(v[1:]) != np.signbit(v[:-1])))
        tone = crossings * self.AUDIO_RATE / (2.0 * len(v))
        self.mic_tone = tone if peak > 300 else None

    def tx_state(self):
        b = self.bands[self.op]
        if not self._tx:
            return {"tx": False}
        mode = "DN" if b.mode == "DN" else "FM"
        return {"tx": True, "carrier": True, "band": b.name, "hz": b.hz, "watts": 5.0, "mode": mode,
                "dev_hz": round(5000.0 * min(1.0, self.mic_peak / 32768.0 * 2), 1),
                "tone_hz": None if self.mic_tone is None else round(self.mic_tone, 1), "ctcss_hz": None}

    # ---- outputs ---------------------------------------------------------
    def leds(self):
        out = {}
        for b in self.bands.values():
            rgb = (0, 0, 0)
            if self.on:
                if self._tx and b.name == self.op:
                    rgb = (255, 40, 30)
                elif b.busy is not None and (self.dual or b.name == self.op):
                    digital = b.busy.get("mod") == "c4fm" and b.mode != "FM"
                    rgb = (40, 110, 255) if digital else (40, 230, 90)
            out["BUSY_" + b.name] = rgb
        out["STROBE"] = (0, 0, 0)
        return out

    def status(self):
        a, b = self.bands["A"], self.bands["B"]
        return {"on": self.on, "battery": self.battery, "backlight": 1.0 if self.on else 0.0,
                "firmware": {"main": "none (fake radio)", "sub": "none (fake radio)"},
                "jacks": dict(self.jacks),
                "sd": self.sd, "note": f"fake radio: {self.op}-band operating, A {a.hz / 1e6:.4f} MHz {a.mode}, "
                                       f"B {b.hz / 1e6:.4f} MHz {b.mode}, {self.events} input events"}

    def lcd_rgb(self):
        key = (int(self.now) if self.on else -1)
        if self._dirty or key != self._drawn:
            self._dirty, self._drawn = False, key
            self._frame = self._draw().tobytes()
        return self._frame

    def _draw(self):
        W, H = self.LCD_W, self.LCD_H
        im = Image.new("RGB", (W, H), (0, 0, 0))
        if not self.on:
            return im
        d = ImageDraw.Draw(im)
        small, mid, big = _font(11), _font(16), _font(40)
        if self.now - self.on_at < 1.0:
            d.text((W // 2, 96), "FT5D", font=big, fill=(255, 255, 255), anchor="mm")
            d.text((W // 2, 140), "fake radio (no firmware)", font=mid, fill=(150, 160, 175), anchor="mm")
            return im
        # status bar
        d.rectangle((0, 0, W, 21), fill=(22, 26, 32))
        d.rectangle((4, 6, 26, 16), outline=(120, 230, 120)); d.rectangle((6, 8, 24, 14), fill=(120, 230, 120))
        x = 34
        for text, show, colour in (("LOCK", self.lock, (255, 200, 60)), ("SD", self.sd, (230, 230, 230)),
                                   ("SQL", self.now < self.sql_adjust, (90, 170, 255))):
            if show:
                d.text((x, 4), text, font=small, fill=colour)
                x += 8 * len(text) + 6
        t = int(self.now)
        d.text((W - 4, 4), f"T+{t // 3600:02d}:{t // 60 % 60:02d}:{t % 60:02d}", font=small, fill=(200, 205, 215), anchor="ra")
        if self.screen == "setup":
            d.text((8, 28), "SETUP MENU", font=mid, fill=(255, 255, 255))
            for i, item in enumerate(("DISPLAY", "TX/RX", "MEMORY", "SIGNALING", "SCAN", "GM", "WIRES-X", "CONFIG",
                                      "APRS", "SD CARD", "OPTION", "CALLSIGN")):
                d.rectangle((6 + 105 * (i % 3), 56 + 34 * (i // 3), 104 + 105 * (i % 3), 84 + 34 * (i // 3)),
                            outline=(90, 100, 115))
                d.text((55 + 105 * (i % 3), 70 + 34 * (i // 3)), item, font=small, fill=(230, 230, 230), anchor="mm")
        else:
            rows = ("A", "B") if self.dual else (self.op,)
            for i, name in enumerate(rows):
                b, y = self.bands[name], 24 + 86 * i
                op = name == self.op
                colour = (255, 255, 255) if op else (120, 125, 135)
                d.text((6, y), "VFO", font=small, fill=colour)
                d.text((250, y + 6), f"{b.hz / 1e6:.3f}", font=big, fill=colour, anchor="ra")
                d.rectangle((262, y + 12, 312, y + 34), fill=(190, 30, 30) if b.mode in ("DN", "AMS") else (60, 66, 78))
                d.text((287, y + 23), b.mode, font=mid, fill=(255, 255, 255), anchor="mm")
                d.rectangle((6, y + 60, 22, y + 76), fill=(200, 30, 30) if name == "A" else (30, 90, 200))
                d.text((14, y + 68), name, font=small, fill=(255, 255, 255), anchor="mm")
                tx = self._tx and op
                for k in range(10):
                    lit = k < (10 if tx else b.level)
                    d.rectangle((30 + 14 * k, y + 62, 40 + 14 * k, y + 74),
                                fill=((230, 60, 50) if tx else (90, 220, 120)) if lit else (40, 44, 52))
                d.text((180, y + 61), "TX" if tx else "BUSY" if b.busy else "", font=small, fill=(255, 255, 255))
                d.text((312, y + 61), f"SQL {b.sql}" if self.now < self.sql_adjust and op else f"VOL {b.vol}",
                       font=small, fill=(230, 80, 80), anchor="ra")
            if self.screen == "fmenu":
                labels = ("TXPWR", "HOME", "REV", "", "SCAN", "D.RCV", "P.RCVR", "A.DUAL", "DG-ID", "REC", "LOG", "FWD")
                for i, text in enumerate(labels):
                    box = (2 + 80 * (i % 4), 110 + 43 * (i // 4), 78 + 80 * (i % 4), 150 + 43 * (i // 4))
                    d.rectangle(box, fill=(30, 34, 42), outline=(110, 118, 132))
                    d.text(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2), text, font=small, fill=(255, 255, 255), anchor="mm")
            else:
                for i, text in enumerate(("M>V", "TX AUTO", "MODE")):
                    d.rectangle((2 + 107 * i, 198, 104 + 107 * i, 237), fill=(30, 34, 42), outline=(110, 118, 132))
                    d.text((53 + 107 * i, 218), text, font=mid, fill=(255, 255, 255), anchor="mm")
        closed = [name for name, c in self.jacks.items() if c]
        if self.keys or closed:
            d.rectangle((0, 180, W, 195), fill=(0, 0, 0))
            d.text((4, 181), "keys: " + " ".join([k + ("(held)" if k in self.held else "") for k in self.keys] + closed),
                   font=small, fill=(255, 210, 90))
        if self.message[0]:
            d.rectangle((50, 92, 270, 136), fill=(20, 30, 70), outline=(200, 210, 255))
            d.text((160, 114), self.message[0], font=mid, fill=(255, 255, 255), anchor="mm")
        if self.last_touch:
            x, y = self.last_touch
            colour = (255, 80, 220) if self.touch_at else (120, 60, 110)
            d.line((x - 7, y, x + 7, y), fill=colour); d.line((x, y - 7, x, y + 7), fill=colour)
            d.text((min(x + 9, W - 52), max(y - 14, 22)), f"{x},{y}", font=small, fill=colour)
        return im
