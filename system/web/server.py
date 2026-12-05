"""Web front panel for the FT5DR co-simulation.

    nix develop -c python3 system/web/server.py --fake
    then open http://127.0.0.1:8011/

One thread owns the radio and steps it; HTTP threads only read snapshots that
thread publishes and queue inputs for it.  Nothing beyond the Python standard
library, numpy and Pillow.

    GET  /               the page (index.html beside this file)
    GET  /config         JSON: key and knob names, LCD size, audio rate
    GET  /state          JSON: time, speed, LEDs, keys down, transmit monitor, bench settings, log,
                         and "cw": the transmitter's keying (trace, decoded Morse), see Sim._cw_public()
    GET  /lcd.png        the LCD, 320x240 (state["frame"] counts the changes)
    GET  /audio/stream   speaker audio: raw 16-bit little-endian mono PCM from sample
                         ?since=N (or from "now"); headers X-Audio-Start, X-Audio-Next,
                         X-Audio-Rate, X-Audio-Epoch
    POST /mic            microphone audio from the browser: raw 16-bit little-endian
                         mono PCM at the radio's AUDIO_RATE (used when the mic source
                         is "browser"); ?clear=1 drops what is queued
    POST /input          one JSON action, see Sim.apply()


The interface the server needs from the radio
=============================================

The server drives one object, described by `RadioAPI` below.  `--fake` uses
system/fakeradio.py; without it the server imports `Radio` from
system/cosim.py (to be written; it only has to provide these methods).  All
calls are made from the one simulation thread.  Times are seconds of the
radio's own (virtual) time; the server paces `step()` so that virtual time
does not run ahead of the wall clock, and copes with a radio that runs slower.

Names
-----
KEYS   "PTT"     side: push to talk (hold to transmit)
       "MONI"    side: MONI/T-CALL (opens the squelch, or 1750 Hz tone call)
       "SQL"     side: SQL (then VOL sets the squelch level)
       "POWER"   side: Power (Lock) switch: hold to switch on or off, tap for key lock
       "F_MENU"  front: F MENU   (hold: Setup Menu)
       "A_B"     front: A/B      (hold: dual band / mono band)
       "BAND"    front: BAND
       "GM_X"    front: GM/X     (hold: WIRES-X)
       "V_M"     front: V/M      (hold: write memory)
       "PMG"     front: PMG      (hold: write PMG memory)
       "BACK"    front: BACK
KNOBS  "DIAL"    top, inner: detented encoder; +1 is one click clockwise (frequency up)
       "VOL"     top, outer ring: encoder; +1 is one click clockwise (louder)
JACKS  optional (for the CW mod; a radio without `JACKS` simply has none):
       "KEY"         a straight key on the microphone jack's PTT line
       "PADDLE_DIT"  a paddle's dit contact, on the same line
       "PADDLE_DAH"  a paddle's dah contact, on the DATA jack's serial input
BANDS  "A", "B"  the two receivers
LEDS   "BUSY_A", "BUSY_B"   the two TX/BUSY indicators above the LCD
       "STROBE"             the white LED (LED LIGHT, APRS message flash)

Units
-----
LCD     320 x 240 pixels, 24-bit RGB, 3 bytes per pixel (R, G, B), rows top to
        bottom, pixels left to right: 230400 bytes.  Touch coordinates are these
        pixels: x 0..319 left to right, y 0..239 top to bottom.
audio   16-bit signed little-endian mono PCM at `AUDIO_RATE` Hz (an attribute
        of the radio; the fake uses 16000), both for the speaker and the
        microphone.  Full scale (+-32767) is the loudest the speaker amplifier
        goes, and a microphone signal that fully deviates the transmitter.
RF      frequency in Hz, level in dBm at the antenna jack (50 ohm).
LED     (r, g, b), each 0..255; (0, 0, 0) is off.
"""
import argparse
import io
import json
import math
import os
import queue
import signal
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional, Protocol
from urllib.parse import parse_qs, urlsplit

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import cwkey                                    # noqa: E402

CW_IMAGE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "mods", "cw", "build", "FT5D_MAIN_v1.21_cw.bin")
CW_RAM = 0xFF7000           # the CW mod's variables (cw_ram in mods/cw/fw.ld): +0 mode, +0x22 WPM
CW_KEYER = False            # set by --cw: the image running is the mod's

MODULATIONS = ("none", "fm", "am", "c4fm", "file")


class RadioAPI(Protocol):
    """What the server calls.  See the module docstring for names and units."""

    KEYS: tuple                 # the key names above
    KNOBS: tuple                # ("DIAL", "VOL")
    AUDIO_RATE: int             # Hz, speaker and microphone
    now: float                  # virtual seconds since the object was made

    def step(self, seconds: float) -> Optional[str]:
        """Run the radio for `seconds` of virtual time (the server asks for
        0.02 s at a time).  Returns None, or a sentence saying why the
        simulation cannot continue (the server shows it and stops stepping)."""

    def power(self, on: bool) -> None:
        """Fit (True) or remove (False) the battery pack.  This is the supply,
        not the Power switch: switching on and off is key("POWER", ...)."""

    def erase_settings(self) -> None:
        """Optional.  Blank the settings memory (EEPROM), as it is in a radio that has never
        been switched on; the server follows with reset() and a power-on, and the firmware
        then writes its defaults and asks for the call sign."""

    def reset(self) -> None:
        """Battery out and in again: every CPU restarts, with no key down.  The
        server then presses keys and holds "POWER" for a power-on combination."""

    def key(self, name: str, down: bool) -> None:
        """Press (True) or release (False) one of KEYS.  Presses are levels,
        not events: the firmware times its own short and long presses."""

    def touch(self, x: int, y: int, down: bool) -> None:
        """Finger on the touch panel at LCD pixel (x, y).  Called with
        down=True when it lands and again each time it moves, and once with
        down=False (and the last position) when it lifts."""

    def turn(self, knob: str, clicks: int) -> None:
        """Turn "DIAL" or "VOL" by `clicks` detents, positive clockwise.  The
        server sends at most a few clicks per step."""

    def lcd_rgb(self) -> bytes:
        """The picture on the LCD now: 320*240*3 bytes of RGB.  Called up to
        20 times a second; should be cheap when nothing changed.  A dark
        (switched-off) panel is all zero."""

    def leds(self) -> dict:
        """{"BUSY_A": (r, g, b), "BUSY_B": (r, g, b), "STROBE": (r, g, b)}."""

    def audio_out(self, n: int) -> bytes:
        """Remove and return up to `n` samples the speaker amplifier was given
        since the last call (fewer, or b"", if there are none yet)."""

    def mic_in(self, samples: bytes) -> None:
        """The internal microphone's signal for the next stretch of virtual
        time.  Called before every step() with exactly that step's worth of
        samples (silence when nothing is fed to the microphone)."""

    def set_signals(self, signals: list) -> None:
        """Replace the signals on the air.  Each is a dict:
            hz       carrier frequency
            dbm      level at the antenna jack
            mod      "none" (plain carrier), "fm", "am", "c4fm" or "file"
            tone_hz  modulating tone for fm / am
            dev_hz   peak deviation for fm (and for "file", which is FM)
            depth    modulation depth for am, 0..1
            file     path of a WAV file to modulate with, for "file"
        "c4fm" is a placeholder for a C4FM (System Fusion) transmission until
        there is something that generates one."""

    def set_antenna(self, band: str, loss_db: Optional[float]) -> None:
        """What receiver "A" or "B" is connected to: the signals of
        set_signals() through `loss_db` of attenuation (0 for the antenna
        itself), or None for a dummy load (it hears nothing)."""

    def tx_state(self) -> dict:
        """What the transmitter is putting out.  {"tx": False} on receive, else
            tx        True
            band      "A" or "B"
            hz        carrier frequency
            watts     output power
            mode      "FM", "DN", "VW", "DW" (as the radio names them)
            dev_hz    peak deviation measured over the last moments, or None
            tone_hz   strongest audio tone in the modulation, or None
            ctcss_hz  sub-audible tone, or None
        and, optionally, "carrier": False while the radio is in transmit with the carrier
        keyed off (CW between elements)."""

    def jack(self, name: str, closed: bool) -> None:
        """Optional.  Close (True) or open (False) the contact of one of JACKS."""

    def tx_envelope(self) -> list:
        """Optional.  Remove and return the carrier's on/off transitions since the last call:
        [(virtual seconds, carrier_on), ...] in order."""

    def status(self) -> dict:
        """For the page's readout.  Must have "on" (the radio is switched on)
        and "backlight" (0..1); may have "note" (a line of text), "firmware"
        ({"main": "stock" or the patched image's path, "sub": ...}), "jacks"
        ({name: closed}) and anything else worth showing."""

    def serial_out(self) -> bytes:
        """Remove and return what the radio sent on the DATA terminal's serial
        line (and any diagnostics the simulation wants in the log pane)."""

    def serial_in(self, data: bytes) -> None:
        """Bytes arriving on the DATA terminal's serial line."""

    def insert_sd(self, path: Optional[str]) -> None:
        """Put a microSD card holding the files of directory `path` in the
        slot, or take the card out (None)."""


class Ring:
    """The last `seconds` of 16-bit samples, addressed by absolute sample index."""

    def __init__(self, rate, seconds=60):
        self.buf = np.zeros(int(seconds * rate), dtype="<i2")
        self.head = 0                           # index of the next sample to be written

    @property
    def oldest(self):
        return max(0, self.head - len(self.buf))

    def write(self, v):
        v = v[-len(self.buf):]
        size, pos = len(self.buf), self.head % len(self.buf)
        first = min(len(v), size - pos)
        self.buf[pos:pos + first] = v[:first]
        self.buf[:len(v) - first] = v[first:]
        self.head += len(v)

    def read(self, start, count):
        """(actual start, samples): from `start`, or from the oldest sample kept."""
        start = min(max(start, self.oldest), self.head)
        count = max(0, min(count, self.head - start))
        size, pos = len(self.buf), start % len(self.buf)
        first = min(count, size - pos)
        return start, np.concatenate((self.buf[pos:pos + first], self.buf[:count - first]))


class Mic:
    """What is in front of the radio's microphone: silence, a tone made here,
    or samples the browser posts (played at the radio's own pace)."""

    MAX_SECONDS = 10

    def __init__(self, rate):
        self.rate = rate
        self.source = "silence"
        self.tone_hz = 1000.0
        self.level = 30.0               # percent of full scale
        self.phase = 0.0
        self.lock = threading.Lock()
        self.queue = np.zeros(0, dtype="<i2")

    def push(self, pcm):
        v = np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype="<i2")
        with self.lock:
            self.queue = np.concatenate((self.queue, v))[-self.MAX_SECONDS * self.rate:]
            return len(self.queue)

    def clear(self):
        with self.lock:
            self.queue = np.zeros(0, dtype="<i2")

    def take(self, n):
        """`n` samples, as bytes."""
        if self.source == "tone":
            w = 2 * math.pi * self.tone_hz / self.rate
            v = 32767 * self.level / 100 * np.sin(self.phase + w * np.arange(n))
            self.phase = (self.phase + w * n) % (2 * math.pi)
            return v.astype("<i2").tobytes()
        out = np.zeros(n, dtype="<i2")
        if self.source == "browser":
            with self.lock:
                got = self.queue[:n]
                self.queue = self.queue[n:]
            out[:len(got)] = got
        return out.tobytes()

    def public(self):
        return {"source": self.source, "tone_hz": self.tone_hz, "level": self.level,
                "queued": round(len(self.queue) / self.rate, 2)}


def clean_signal(s):
    """One signal generator's settings, as the page and the radio see them."""
    mod = str(s.get("mod", "none")).lower()
    if mod not in MODULATIONS:
        raise ValueError(f"unknown modulation {mod}")
    return {"on": bool(s.get("on", True)), "hz": float(s["hz"]), "dbm": float(s.get("dbm", -80)), "mod": mod,
            "tone_hz": float(s.get("tone_hz", 1000)), "dev_hz": float(s.get("dev_hz", 3000)),
            "depth": max(0.0, min(1.0, float(s.get("depth", 0.5)))), "file": str(s.get("file", ""))}


class Sim(threading.Thread):
    SLICE = 0.02                # virtual seconds per step
    KEY_MIN = 0.08              # a key or touch stays down at least this long (virtual seconds)
    JACK_MIN = 0.03             # a key-jack contact stays closed at least this long (a 40 WPM dit)
    CW_TRACE = 30.0             # seconds of keying history published for the page's trace
    CW_PAUSE = 3.0              # carrier off this long: what was decoded so far is settled
    CW_WINDOW = 60.0            # most keying, in seconds, decoded as one piece
    CW_TEXT = 2000              # characters of decoded text kept
    TURN_MAX = 4                # encoder clicks handed over per step
    PUBLISH = 0.05              # real seconds between snapshots for the page

    def __init__(self, make_radio, sd=None, signals=(), auto_on=True):
        super().__init__(daemon=True)
        self.make_radio = make_radio
        self.sd_path = sd
        self.auto_on = auto_on
        self.inbox = queue.Queue()
        self.lock = threading.Lock()
        self.state = {"t": 0.0, "status": "starting", "frame": 0}
        self.lcd_png = b""
        self.lcd_frame = 0
        self._lcd_sum = None
        self.log = []
        self.log_seq = 0
        self._serial_tail = ""
        self.releases = []                  # (virtual time, callback)
        self.down = {}                      # key -> virtual time it went down
        self.touch_down = None              # virtual time the finger landed
        self.jacks = {}                     # jack -> virtual time its contact closed
        self.cw_encode, self.cw_decode, self.cw_codec = cwkey.codec()
        self.cw_plan = []                   # text being sent: (virtual time, KEY closed), in order
        self.cw_key = False                 # the sender is holding the KEY jack closed
        self.cw_trace = []                  # [t, on]: the carrier's transitions, last CW_TRACE s
        self.cw_window = []                 # (t, on): transitions not yet settled into cw_done
        self.cw_done = ""                   # decoded text that will not change any more
        self.cw_tail = ""                   # decoded text of cw_window
        self.cw_on = False                  # the carrier, by the last transition
        self.cw_wpm = None
        self.cw_error = None
        self.pending_turns = {}
        self.signals = [clean_signal(s) for s in signals]
        self.antenna = {"A": 0.0, "B": 0.0}
        self.battery = True
        self.speed = 0.0
        self.status = "starting"
        self.last_tx = None
        self._tx_since = None
        self.radio = None
        self.rate = 16000
        self.ring = None
        self.mic = None
        self.epoch = int.from_bytes(os.urandom(4), "little")
        self.ready = threading.Event()
        self.stop = threading.Event()

    # ---- inputs (simulation thread) --------------------------------------
    def say(self, text):
        self.log.append(f"[{self.radio.now:8.2f}] {text}")
        self.log_seq += 1
        del self.log[:-200]

    def later(self, seconds, fn):
        self.releases.append((self.radio.now + seconds, fn))

    def _key(self, name, down):
        r = self.radio
        if down:
            if name not in self.down:
                self.down[name] = r.now
                r.key(name, True)
        elif name in self.down:
            def up():
                if self.down.pop(name, None) is not None:
                    r.key(name, False)
            wait = self.down[name] + self.KEY_MIN - r.now
            self.later(wait, up) if wait > 0 else up()

    def _jack(self, name, closed):
        r = self.radio
        if closed:
            if name not in self.jacks:
                self.jacks[name] = r.now
                self._set_jack(name)
        elif name in self.jacks:
            def up():
                if self.jacks.pop(name, None) is not None:
                    self._set_jack(name)
            wait = self.jacks[name] + self.JACK_MIN - r.now
            self.later(wait, up) if wait > 0 else up()

    def _set_jack(self, name):
        """The contact as the radio sees it: closed by the page, or (KEY) by the text sender."""
        self.radio.jack(name, name in self.jacks or (name == "KEY" and self.cw_key))

    # ---- Morse: sending text, and watching the transmitter ------------------
    def _cw_send(self, text, wpm):
        r = self.radio
        plan = self.cw_encode(text, wpm)
        if not plan:
            return self.say("CW: nothing to send")
        unit = 1.2 / wpm
        # After what is already queued (a word space later), or a moment from now.
        t = self.cw_plan[-1][0] + 7 * unit if self.cw_plan else r.now + 0.05
        for down, seconds in plan:
            self.cw_plan.append((t, bool(down)))
            t += float(seconds)
        if self.cw_plan[-1][1]:
            self.cw_plan.append((t, False))
        self.say(f"CW send at {wpm:g} WPM: {text}")

    def _cw_stop(self):
        self.cw_plan = []
        if self.cw_key:
            self.cw_key = False
            self._set_jack("KEY")

    def _cw_play(self):
        """Do the sender's key movements that are due; returns the time to the next one."""
        r = self.radio
        while self.cw_plan and self.cw_plan[0][0] <= r.now + 25e-6:
            self.cw_key = self.cw_plan.pop(0)[1]
            self._set_jack("KEY")
        return self.cw_plan[0][0] - r.now if self.cw_plan else None

    def _cw_clear(self):
        self.cw_window = []
        self.cw_done = self.cw_tail = ""
        self.cw_wpm = None

    def _cw_decode(self, transitions):
        try:
            return self.cw_decode(list(transitions), None).strip()
        except Exception as e:                      # a decoder fault must not stop the radio
            if self.cw_error != repr(e):
                self.cw_error = repr(e)
                self.say(f"CW decoder error: {e!r}")
            return ""

    def _cw_watch(self):
        """Collect the keying's transitions; keep the trace and the decoded text up to date.
        The keying is the carrier, except with the CW mod's image (--cw), which holds an FM
        carrier up for the over and keys a tone on it: there it is the tone."""
        r = self.radio
        new = [(float(t), bool(on)) for t, on in r.tx_envelope()] if hasattr(r, "tx_envelope") else []
        if CW_KEYER and hasattr(r, "tone_envelope"):
            new = [(float(t), bool(on)) for t, on in r.tone_envelope()]
        now = r.now
        if new:
            self.cw_on = new[-1][1]
            self.cw_trace += [[round(t, 4), on] for t, on in new]
            self.cw_window += new
            while self.cw_window and not self.cw_window[0][1]:      # start at a key-down
                del self.cw_window[0]
            # Longer than CW_WINDOW without a pause: settle the older half.
            if self.cw_window and now - self.cw_window[0][0] > self.CW_WINDOW:
                cut = next((i for i, (t, on) in enumerate(self.cw_window)
                            if on and t >= now - self.CW_WINDOW / 2), len(self.cw_window))
                self.cw_done = (self.cw_done + " " + self._cw_decode(self.cw_window[:cut])).strip()
                del self.cw_window[:cut]
            whole = self.cw_window if not self.cw_on else self.cw_window[:-1]   # finished elements
            self.cw_tail = self._cw_decode(whole)
            self.cw_wpm = cwkey.wpm_estimate(whole) or self.cw_wpm
        elif self.cw_window and not self.cw_on and now - self.cw_window[-1][0] > self.CW_PAUSE:
            self.cw_done = (self.cw_done + " " + self.cw_tail).strip()
            self.cw_window, self.cw_tail = [], ""
        self.cw_done = self.cw_done[-self.CW_TEXT:]
        while self.cw_trace and self.cw_trace[0][0] < now - self.CW_TRACE:
            del self.cw_trace[0]

    def _cw_public(self):
        """state["cw"]:
            carrier   the keying is on now (by its last transition): the carrier, or with --cw the mod's keyed tone
            wpm_est   keying speed measured from the elements, or null
            text      what the decoder made of the keying since the last "cw_clear"
            trace     [[virtual seconds, on], ...]: the keying's transitions in the last 30 s
                      (before the first one it was the opposite of it)
            sending   a "cw_send" text is being keyed
            decoder   where encode / decode come from: "mods/cw/morse.py" or "built-in"
            keyer     with --cw: {"mode": "off" | "straight" | "iambic", "wpm": N or null}, read
                      from the mod's variables in MAIN's RAM (mods/cw/README.md); else null
        """
        keyer = None
        mem = getattr(getattr(getattr(self.radio, "main", None), "cpu", None), "mem", None)
        if CW_KEYER and mem is not None:
            keyer = {"mode": ("off", "straight", "iambic")[mem[CW_RAM] % 3], "wpm": mem[CW_RAM + 0x22] or None}
        return {"carrier": self.cw_on, "wpm_est": self.cw_wpm, "keyer": keyer,
                "text": (self.cw_done + " " + self.cw_tail).strip(),
                "trace": list(self.cw_trace), "sending": bool(self.cw_plan) or self.cw_key,
                "decoder": self.cw_codec}

    def apply(self, a):
        """One action from POST /input:

        {"type": "key", "name": K, "down": bool}       press or release (see KEYS)
        {"type": "key", "name": K, "tap": seconds}     press now, release after that much virtual time
        {"type": "touch", "x": X, "y": Y, "down": bool}   finger down / moved (down true), lifted (false)
        {"type": "knob", "name": "DIAL"|"VOL", "clicks": N}
        {"type": "signals", "signals": [{on, hz, dbm, mod, tone_hz, dev_hz, depth, file}, ...]}
        {"type": "antenna", "band": "A"|"B", "loss_db": number or null}    null: dummy load
        {"type": "mic", "source": "silence"|"tone"|"browser", "tone_hz": F, "level": percent}
        {"type": "battery", "on": bool}                fit or remove the battery pack
        {"type": "reset"}                              battery out and in; the radio is left as the firmware leaves it
        {"type": "boot", "keys": [K, ...], "hold": s}  reset, then hold those keys and POWER for `hold` seconds
        {"type": "erase"}                              blank the settings memory, then power on: a new radio (call sign prompt)
        {"type": "sd", "path": DIR} / {"type": "sd", "action": "eject"}
        {"type": "serial", "text": "..."}              send a line to the DATA terminal
        {"type": "jack", "name": J, "closed": bool}    close or open a key-jack contact (see JACKS);
                                                       "tap": seconds closes it for that long
        {"type": "cw_send", "text": "...", "wpm": N, "mode": "straight"}
                                                       key the text in Morse on the KEY jack, timed in
                                                       virtual time (queued behind a text still going out)
        {"type": "cw_stop"}                            stop sending, key up
        {"type": "cw_clear"}                           forget the decoded text
        """
        r = self.radio
        kind = a.get("type")
        if kind == "key":
            name = a["name"]
            if name not in r.KEYS:
                return self.say(f"unknown key {name}")
            if "tap" in a:
                self._key(name, True)
                self.later(max(self.KEY_MIN, float(a["tap"])), lambda: self._key(name, False))
            else:
                self._key(name, bool(a["down"]))
        elif kind == "jack":
            name = a["name"]
            if name not in getattr(r, "JACKS", ()):
                return self.say(f"unknown jack {name}")
            if "tap" in a:
                self._jack(name, True)
                self.later(max(self.JACK_MIN, float(a["tap"])), lambda: self._jack(name, False))
            else:
                self._jack(name, bool(a["closed"]))
        elif kind == "cw_send":
            if "KEY" not in getattr(r, "JACKS", ()):
                return self.say("this radio has no KEY jack")
            if a.get("mode", "straight") != "straight":
                return self.say("CW send: only mode \"straight\" (the KEY jack) is implemented")
            self._cw_send(str(a.get("text", ""))[:500], max(5.0, min(60.0, float(a.get("wpm", 20)))))
        elif kind == "cw_stop":
            if self.cw_plan or self.cw_key:
                self.say("CW send stopped")
            self._cw_stop()
        elif kind == "cw_clear":
            self._cw_clear()
        elif kind == "touch":
            x, y = max(0, min(319, int(a["x"]))), max(0, min(239, int(a["y"])))
            if a.get("down", True):
                if self.touch_down is None:
                    self.touch_down = r.now
                r.touch(x, y, True)
            elif self.touch_down is not None:
                def up():
                    self.touch_down = None
                    r.touch(x, y, False)
                wait = self.touch_down + self.KEY_MIN - r.now
                self.later(wait, up) if wait > 0 else up()
        elif kind == "knob":
            name = a["name"]
            if name not in r.KNOBS:
                return self.say(f"unknown knob {name}")
            self.pending_turns[name] = self.pending_turns.get(name, 0) + int(a["clicks"])
        elif kind == "signals":
            self.signals = [clean_signal(s) for s in a["signals"]][:8]
            self._push_signals()
        elif kind == "antenna":
            band = a["band"]
            if band not in self.antenna:
                return self.say(f"unknown band {band}")
            self.antenna[band] = None if a.get("loss_db") is None else float(a["loss_db"])
            r.set_antenna(band, self.antenna[band])
        elif kind == "mic":
            if a.get("source") in ("silence", "tone", "browser"):
                self.mic.source = a["source"]
            self.mic.tone_hz = max(20.0, min(self.rate / 2 - 100, float(a.get("tone_hz", self.mic.tone_hz))))
            self.mic.level = max(0.0, min(100.0, float(a.get("level", self.mic.level))))
        elif kind == "battery":
            self.battery = bool(a["on"])
            r.power(self.battery)
            self.say("battery " + ("fitted" if self.battery else "removed"))
        elif kind == "erase":
            if not hasattr(r, "erase_settings"):
                self.say("this radio cannot erase its settings memory")
                return
            r.erase_settings()
            self.say("settings memory erased")
            self.apply({"type": "boot", "keys": []})
        elif kind in ("reset", "boot"):
            for name in list(self.down):
                r.key(name, False)
            self.down.clear()
            self._cw_stop()
            for name in list(self.jacks):
                del self.jacks[name]
                r.jack(name, False)
            self.releases = []
            self.battery = True
            r.power(True)
            r.reset()
            self.status = "running"
            if kind == "boot":
                keys = [k for k in a.get("keys", []) if k in r.KEYS and k != "POWER"]
                hold = max(1.2, min(10.0, float(a.get("hold", 2.0))))
                for name in keys:
                    self._key(name, True)
                # The firmware needs 0.71 s from reset to reach standby with the Power-switch
                # interrupt armed (measured); a press that starts earlier is not seen when the
                # stored power state is "off" or the EEPROM is blank.
                self.later(1.0, lambda: self._key("POWER", True))
                self.later(1.0 + hold, lambda: self._key("POWER", False))
                for name in keys:
                    self.later(1.2 + hold, lambda name=name: self._key(name, False))
                self.say("power on" + (" holding " + " + ".join(keys) if keys else ""))
            else:
                self.say("reset")
        elif kind == "sd":
            path = None if a.get("action") == "eject" else os.path.abspath(os.path.expanduser(str(a.get("path", "")).strip() or "."))
            if path and not os.path.isdir(path):
                return self.say(f"microSD: {path} is not a directory")
            self.sd_path = path
            r.insert_sd(path)
            self.say(f"microSD card: {path}" if path else "microSD card removed")
        elif kind == "serial":
            text = str(a.get("text", ""))
            r.serial_in(text.encode("latin-1", "replace") + b"\r\n")
            self.say(f"DATA < {text}")
        else:
            self.say(f"unknown action {kind}")

    def _push_signals(self):
        self.radio.set_signals([{k: v for k, v in s.items() if k != "on"} for s in self.signals if s["on"]])

    def _turn(self):
        for name in list(self.pending_turns):
            steps = self.pending_turns[name]
            n = max(-self.TURN_MAX, min(self.TURN_MAX, steps))
            if n:
                self.radio.turn(name, n)
            if steps == n:
                del self.pending_turns[name]
            else:
                self.pending_turns[name] = steps - n

    def _serial(self):
        data = self.radio.serial_out()
        if not data:
            return
        text = self._serial_tail + data.decode("latin-1")
        *lines, self._serial_tail = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for line in lines:
            self.log.append("DATA > " + "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in line))
            self.log_seq += 1
        del self.log[:-200]

    # ---- snapshots -------------------------------------------------------
    def _publish(self):
        r = self.radio
        frame = r.lcd_rgb()
        s = zlib.adler32(frame)
        png = None
        if s != self._lcd_sum and len(frame) == 320 * 240 * 3:
            self._lcd_sum = s
            buf = io.BytesIO()
            Image.frombytes("RGB", (320, 240), frame).save(buf, "PNG", compress_level=1)
            png = buf.getvalue()
        tx = dict(r.tx_state())
        if tx.get("tx"):
            tx["dbm"] = round(10 * math.log10(max(tx.get("watts", 0), 1e-9) * 1000), 1)
            if self._tx_since is None:
                self._tx_since = r.now
            self.last_tx = dict(tx, seconds=round(r.now - self._tx_since, 1))
        else:
            self._tx_since = None
        state = {
            "t": round(r.now, 2), "speed": round(self.speed, 3), "status": self.status,
            "radio": r.status(), "battery": self.battery,
            "leds": {k: list(v) for k, v in r.leds().items()},
            "keys": sorted(self.down), "touch": self.touch_down is not None,
            "jacks": sorted(self.jacks), "cw": self._cw_public(),
            "tx": tx, "last_tx": self.last_tx,
            "signals": self.signals, "antenna": self.antenna, "mic": self.mic.public(),
            "sd": self.sd_path or "",
            "audio": {"rate": self.rate, "head": self.ring.head, "epoch": self.epoch},
            "frame": self.lcd_frame + (1 if png else 0),
            "log_seq": self.log_seq, "log": self.log[-80:],
        }
        with self.lock:
            if png:
                self.lcd_png = png
                self.lcd_frame += 1
            self.state = state

    def run(self):
        try:
            self._session()
        except Exception as e:
            with self.lock:
                self.state = dict(self.state, status=f"simulator error: {e!r}")
            self.ready.set()
            raise

    def _session(self):
        self.radio = r = self.make_radio()
        self.rate = int(r.AUDIO_RATE)
        self.ring = Ring(self.rate)
        self.mic = Mic(self.rate)
        if self.sd_path:
            r.insert_sd(self.sd_path)
        for band, loss in self.antenna.items():
            r.set_antenna(band, loss)
        self._push_signals()
        self.status = "running"
        if self.auto_on:
            self.apply({"type": "boot", "keys": []})
        self.ready.set()
        real0, virtual0 = time.monotonic(), r.now
        mark_real, mark_virtual = real0, r.now
        last_publish = 0.0
        owed = 0.0                              # microphone samples not yet handed over (fraction)
        while not self.stop.is_set():
            while True:
                try:
                    self.apply(self.inbox.get_nowait())
                except queue.Empty:
                    break
                except Exception as e:           # a bad request must not stop the radio
                    self.say(f"input error: {e!r}")
            if self.status == "running":
                now = r.now
                due = [fn for t, fn in self.releases if t <= now]
                self.releases = [(t, fn) for t, fn in self.releases if t > now]
                for fn in due:
                    fn()
                self._turn()
                # A text being sent moves the key at its own times, not at slice boundaries.
                wait = self._cw_play() if self.cw_plan else None
                dt = self.SLICE if wait is None else max(50e-6, min(self.SLICE, wait))
                owed += dt * self.rate
                r.mic_in(self.mic.take(int(owed)))
                owed -= int(owed)
                why = r.step(dt)
                self._cw_watch()
                if why:
                    self.status = f"stopped: {why}"
                pcm = r.audio_out(self.rate)
                if pcm:
                    with self.lock:
                        self.ring.write(np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype="<i2"))
                self._serial()
            real = time.monotonic()
            if real - last_publish >= self.PUBLISH:
                last_publish = real
                self._publish()
            if real - mark_real >= 1.0:
                self.speed = (r.now - mark_virtual) / (real - mark_real)
                mark_real, mark_virtual = real, r.now
            ahead = (r.now - virtual0) - (real - real0)
            if self.status != "running":
                time.sleep(0.05)
                real0, virtual0 = time.monotonic(), r.now
            elif ahead > 0:
                time.sleep(min(ahead, 0.1))
            elif ahead < -0.25:                  # slower than real time: do not try to catch up
                real0, virtual0 = real, r.now


class Handler(BaseHTTPRequestHandler):
    sim = None

    def log_message(self, *args):
        pass

    def _send(self, code, ctype, body, headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, "application/json", json.dumps(obj).encode())

    def do_GET(self):
        url = urlsplit(self.path)
        sim = self.sim
        if url.path == "/":
            self._send(200, "text/html; charset=utf-8", open(os.path.join(HERE, "index.html"), "rb").read())
        elif url.path == "/config":
            r = sim.radio
            self._json({"keys": list(r.KEYS), "knobs": list(r.KNOBS), "bands": ["A", "B"], "lcd": [320, 240],
                        "jacks": list(getattr(r, "JACKS", ())),
                        "audio_rate": sim.rate, "modulations": list(MODULATIONS), "radio": type(r).__name__})
        elif url.path == "/state":
            with sim.lock:
                body = json.dumps(sim.state).encode()
            self._send(200, "application/json", body)
        elif url.path == "/lcd.png":
            with sim.lock:
                body = sim.lcd_png
            self._send(200 if body else 503, "image/png", body)
        elif url.path == "/audio/stream":
            q = parse_qs(url.query)
            try:
                since = int(q["since"][0]) if "since" in q else None
                limit = max(0, min(sim.rate * 30, int(q.get("max", [sim.rate * 10])[0])))
            except ValueError:
                return self._send(400, "text/plain", b"since and max must be integers")
            with sim.lock:
                start, v = sim.ring.read(sim.ring.head if since is None else since, limit)
                pcm = v.tobytes()
            self._send(200, "application/octet-stream", pcm, (
                ("X-Audio-Start", start), ("X-Audio-Next", start + len(pcm) // 2), ("X-Audio-Rate", sim.rate),
                ("X-Audio-Epoch", sim.epoch)))
        else:
            self._send(404, "text/plain", b"not found")

    def do_POST(self):
        url = urlsplit(self.path)
        sim = self.sim
        try:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        except ValueError:
            return self._send(400, "text/plain", b"bad Content-Length")
        if url.path == "/mic":
            if "clear" in parse_qs(url.query):
                sim.mic.clear()
            if len(body) > 2 * sim.rate * Mic.MAX_SECONDS:
                return self._send(413, "text/plain", b"clip too long")
            return self._json({"queued": round(sim.mic.push(body) / sim.rate, 2), "rate": sim.rate})
        if url.path != "/input":
            return self._send(404, "text/plain", b"not found")
        try:
            action = json.loads(body)
            if not isinstance(action, dict):
                raise ValueError("expected an object")
        except ValueError as e:
            return self._send(400, "text/plain", str(e).encode())
        sim.inbox.put(action)
        self._json({})


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--fake", action="store_true",
                    help="use the stand-in radio of system/fakeradio.py instead of the firmware co-simulation")
    ap.add_argument("--sd", metavar="DIR", help="directory to present as the microSD card")
    ap.add_argument("--off", action="store_true", help="do not hold the Power switch at start; leave the radio off")
    ap.add_argument("--signal", action="append", default=[], metavar="HZ:DBM[:MOD[:TONE_HZ]]",
                    help="a signal on the air at start-up, e.g. 145000000:-90:fm:1000 (more from the page)")
    ap.add_argument("--main-image", metavar="FILE", help="MAIN firmware image to run instead of FT5D_MAIN_v1.21.bin")
    ap.add_argument("--sub-image", metavar="FILE", help="SUB firmware image to run instead of FT5D_SUB_v1.10.bin")
    ap.add_argument("--cw", action="store_true",
                    help="run the CW-patched MAIN firmware, mods/cw/build/FT5D_MAIN_v1.21_cw.bin "
                         "(build it with: nix develop -c make -C mods/cw)")
    ap.add_argument("--nvram", metavar="FILE",
                    help="settings EEPROM file to load and save instead of state/nvram.bin (created if missing)")
    args = ap.parse_args()
    if args.cw:
        if args.main_image:
            sys.exit("--cw and --main-image both name the MAIN firmware image; give one of them")
        if args.fake:
            sys.exit("--cw runs patched firmware; the fake radio (--fake) has none")
        if not os.path.exists(CW_IMAGE):
            sys.exit(f"the CW-patched firmware {CW_IMAGE} has not been built; run\n"
                     "    nix develop -c make -C mods/cw\nand start the server again")
        args.main_image = CW_IMAGE
        global CW_KEYER
        CW_KEYER = True
    if args.fake:
        from fakeradio import FakeRadio as make_radio
    else:
        try:
            from cosim import Radio
        except ImportError as e:
            sys.exit(f"the firmware co-simulation (system/cosim.py, class Radio) is not available: {e}\n"
                     "run with --fake for the stand-in radio")

        def make_radio():
            return Radio(nvram=args.nvram, main_image=args.main_image, sub_image=args.sub_image)
    signals = []
    for s in args.signal:
        hz, dbm, *rest = s.split(":")
        signals.append({"hz": float(hz), "dbm": float(dbm), "mod": rest[0] if rest else "none",
                        "tone_hz": float(rest[1]) if len(rest) > 1 else 1000.0})
    sd = os.path.abspath(os.path.expanduser(args.sd)) if args.sd else None
    sim = Sim(make_radio, sd=sd, signals=signals, auto_on=not args.off)
    Handler.sim = sim
    sim.start()
    sim.ready.wait()
    if sim.radio is None:
        sys.exit("the radio could not be started")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"FT5DR simulator at http://{args.host}:{args.port}/" + ("  (fake radio)" if args.fake else ""), flush=True)

    def terminate(*_):                      # SIGTERM ends the server the way Ctrl-C does
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    sim.stop.set()


if __name__ == "__main__":
    main()
