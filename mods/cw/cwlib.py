"""Helpers shared by the CW mod's tests: a radio with the patched image, keyed in 1 ms slices."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "system"))
sys.path.insert(0, HERE)
import cosim                                    # noqa: E402
from rfmodel import AUDIO_RATE                  # noqa: E402

STOCK = os.path.join(ROOT, "ft5dr-firmware", "firmware", "FT5D_MAIN_v1.21.bin")
IMAGE = os.path.join(HERE, "build", "FT5D_MAIN_v1.21_cw.bin")
NVRAM = os.path.join(ROOT, "system", "testdata", "defaults.nv")
SLICE = 0.001

fails = []


def check(name, ok, detail=""):
    print(f"{'ok  ' if ok else 'FAIL'} {name}{'  -- ' + str(detail) if detail != '' else ''}", flush=True)
    if not ok:
        fails.append(name)
    return ok


def symbols(image=IMAGE):
    path = os.path.join(os.path.dirname(image), "cw.sym")
    return {f[2]: int(f[0], 16) for f in (line.split() for line in open(path)) if len(f) == 3}


class Rig:
    """cosim.Radio plus what the tests need: stepping that keeps the audio, the carrier
    envelope and the keyed tone's envelope, the mod's variables by name, the last screen frame."""

    VARS = {"mode": 0, "vptt": 1, "state": 2, "out": 3, "onair": 4, "alive": 5, "div": 6, "dit": 7,
            "deb": 8, "kst": 0xB, "tone": 0x12, "scr4": 0x13, "count": 0x14, "sess": 0x15,
            "bk": 0x20, "dd": 0x21, "wpm": 0x22}

    def __init__(self, image=IMAGE, nvram=None, log=True):
        self.r = cosim.Radio(nvram=open(NVRAM, "rb").read() if nvram is None else nvram, log=log, main_image=image)
        self.rf, self.mem = self.r.rf, self.r.main.cpu.mem
        self.ram = symbols(image)["cw_ram"] if isinstance(image, str) and image != STOCK else 0xFF7000
        self.audio = []
        self.env = []                           # (time, on): every carrier transition so far
        self.tone_env = []                      # (time, on): every transition of the keyed tone so far
        self.mic_n = 0
        self.target = 0.0
        self.mic_tone = None                    # Hz: feed a microphone tone while stepping
        self.r.key("PTT", False)
        self.r.main.set_pin("6", 1, 1)          # RxD4 idles high

    @property
    def now(self):
        return self.r.now

    def var(self, name):
        return self.mem[self.ram + self.VARS[name]]

    def word(self, off):
        return self.mem[self.ram + off] << 8 | self.mem[self.ram + off + 1]

    def poke(self, name, v):
        self.mem[self.ram + self.VARS[name]] = v

    def ticks(self):
        return int.from_bytes(bytes(self.mem[self.ram + 0x1C:self.ram + 0x20]), "big")

    def run(self, seconds, step=SLICE):
        n = int(round(seconds / step))
        for _ in range(n):
            if self.mic_tone:
                k = int(round(step * AUDIO_RATE))
                t = (self.mic_n + np.arange(k)) / AUDIO_RATE
                self.mic_n += k
                self.rf.mic((0.5 * np.sin(2 * np.pi * self.mic_tone * t) * 32767).astype(np.int16))
            # cosim.Radio.step() runs whole 50 us slices until its clock passes the end time, and
            # rounding makes "1 ms" 21 slices as often as 20.  Ask for exact slices of an absolute
            # target instead, so that keyed times are what they claim to be.
            self.target = max(self.target, self.r.now - 1e-9) + step
            k = int(round((self.target - self.r.now) / cosim.SLICE))
            if k > 0:
                why = self.r.step(k * cosim.SLICE - 1e-7)
                if why:
                    raise SystemExit(why)
            self.audio.append(self.rf.audio(1 << 16))
            self.env += self.rf.tx_envelope()
            if hasattr(self.rf, "tone_envelope"):
                self.tone_env += self.rf.tone_envelope()

    def boot(self):
        self.run(1.0, 0.02)
        self.r.key("POWER", True); self.run(1.5, 0.02); self.r.key("POWER", False); self.run(4.0, 0.02)

    def press(self, key, hold=0.2, after=1.0):
        self.r.key(key, True); self.run(hold, 0.01); self.r.key(key, False); self.run(after, 0.01)

    def cw_mode(self, want):
        """Hold BACK until the mod is in mode `want` (0 off, 1 straight, 2 iambic)."""
        for _ in range(3):
            if self.var("mode") == want:
                return True
            self.press("BACK", 1.3, 0.9)
        return self.var("mode") == want

    def heard(self, seconds, end=0.0):
        """(rms, peak frequency) of the speaker over `seconds`, ending `end` seconds ago."""
        x = np.concatenate(self.audio).astype(np.float64)
        b = len(x) - int(end * AUDIO_RATE)
        x = x[max(0, b - int(seconds * AUDIO_RATE)):b]
        if not len(x):
            return 0.0, 0.0
        rms = float(np.sqrt(np.mean(x * x)))
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        return rms, float(np.argmax(spec[1:]) + 1) * AUDIO_RATE / len(x)

    def audio_t0(self):
        """Virtual time of the first sample of self.audio (the model makes samples as time passes)."""
        return self.r.now - sum(len(a) for a in self.audio) / AUDIO_RATE

    def screen(self):
        # MAIN's bytes only: SUB may be sending at the same moment, which would split the burst
        for t, d, f in reversed(cosim.frames([x for x in self.r.log if x[1] == "M>S"])):
            if d == "M>S" and 0xF0 <= f[0] <= 0xF8 and len(f) > 6:
                return f
        return b""

    def key_seq(self, keying, setter, tail=0.0):
        """Play [(down, seconds), ...] on setter(level); returns [(t_down, seconds)] as keyed."""
        sent = []
        for down, sec in keying:
            setter(bool(down))
            t = self.r.now
            self.run(sec)
            if down:
                sent.append((t, self.r.now - t))
        setter(False)
        if tail:
            self.run(tail)
        return sent

    # the key inputs
    def ptt(self, down):
        self.r.key("PTT", down)

    def rxd(self, closed):
        self.r.main.set_pin("6", 1, 0 if closed else 1)
