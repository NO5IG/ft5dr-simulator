"""Behavioural stand-in for the FT5DR's RF and audio hardware.

None of this hardware is a processor, so it cannot be emulated; it is modelled from the outside,
driven only by what the real MAIN firmware does to its pins (docs/rf-audio.md gives the firmware
addresses behind every statement):

  * the two LMX2571 synthesizers' register words (Board "pllA"/"pllB") give each receiver's local
    oscillator, whether it is powered, and the transmit frequency;
  * port I bit 1 and latch2 bit 8 gate the audio of receiver A and B; D/A converter "dacA" channels
    3 and 2 are their volume; "dacB" channel 2 is the transmit power reference;
  * the on-chip D/A (DADR0/DADR1) carries the firmware's own tones (DTMF, tone call).

and it drives what the firmware reads back:

  * AN3 / AN5   signal strength of receiver A / B   (S-meter)
  * AN2 / AN4   squelch noise of receiver A / B     (low = quiet = squelch opens)
  * PE3 / PE2   "synthesizer not locked" of A / B   (must be low or the firmware stops receiving)

Interface (see the bottom of docs/rf-audio.md for how Radio should call it):

    rf = RfModel(main_machine, board)
    rf.set_signals([{hz, dbm, mod, tone_hz, dev_hz, depth, file}, ...])
    rf.set_antenna("A", loss_db or None)
    rf.mic(int16 samples)            # before the step they belong to
    rf.update(now, dt)               # once per Radio.step, after the CPUs ran
    rf.audio(n) -> int16 array       # up to n speaker samples, 16 kHz mono
    rf.tx_state() -> dict            # RadioAPI.tx_state
    rf.receivers() -> dict           # per receiver: tuned Hz, squelch, RSSI ... for debugging

It never reads the firmware's RAM.  Everything marked CHOSEN below is a placeholder that nothing
in the firmware pins down (there is no schematic and no measurement of a real radio).
"""
import math
import wave

import numpy as np

AUDIO_RATE = 16000
PCLK = 16_000_000

# First intermediate frequencies (operating manual, specifications; confirmed by the PLL words:
# with 145.000 MHz on A the synthesizer is at 203.050 MHz, with 433.000 MHz on B at 375.850 MHz).
IF_HZ = {"A": 58_050_000.0, "B": 57_150_000.0}
PLL_OF = {"pllA": "A", "pllB": "B"}
LOCK_PIN = {"A": 3, "B": 2}             # port E input bit: high = not locked (firmware 0x31A28, 0x338E0)
RSSI_AN = {"A": 3, "B": 5}              # firmware 0x40542 / 0x407A2
NOISE_AN = {"A": 2, "B": 4}             # firmware 0x3275C / 0x345B0
VOL_DAC = {"A": ("dacA", 3), "B": ("dacA", 2)}      # firmware 0x1EBFE / 0x1EC34
POWER_DAC = ("dacB", 2)                 # firmware 0x376BA
MIC_DAC = ("dacA", 5)                   # firmware 0x37164 (MIC GAIN table 0x3716A)
# The firmware sends each DAC channel's address bit-reversed (table 0x36B4): channel -> address nibble
DAC_ADDR = (0x8, 0x4, 0xC, 0x2, 0xA, 0x6, 0xE, 0x1)
VOL_FULL = 0x78                         # largest value in the firmware's volume table (0x3B6C)

DADR0, DADR1 = 0xFFFF68, 0xFFFF69       # on-chip D/A data registers
TPU1_TGRA = 0xFFFFD8


def lmx2571(regs):
    """Decode a dict {register: 16-bit value} of TI LMX2571 registers.

    Returns None until enough has been written, else a dict:
      powered   not in power-down or reset and a calibration (FCAL_EN) was requested
      set       "F1" or "F2", the register set R0.F1F2_SEL selects
      hz        output frequency: fOSC / R_PRE * MULT / R * prescaler * (N + NUM/DEN) / (CHDIV1 * CHDIV2)
      tx, rx    the RFoutTx / RFoutRx buffer is enabled in that set
      fsk       FSK_EN of that set (modulation through the FSK port)
      fosc      reference frequency, from MULT_WAIT (R35: fOSC in MHz x 20)
    """
    r0 = regs.get(0)
    if r0 is None:
        return None
    s = 16 if r0 & 0x0040 else 0
    need = (1 + s, 2 + s, 3 + s, 4 + s, 5 + s, 6 + s, 7 + s, 0x23)
    if any(k not in regs for k in need):
        return None
    wait = (regs[0x23] >> 3) & 0x7FF
    fosc = wait / 20.0 * 1e6                               # 20 us of OSCin cycles
    r4, r5, r6, r7, r8 = regs[4 + s], regs[5 + s], regs[6 + s], regs[7 + s], regs.get(8 + s, 0)
    n = r4 & 0xFFF
    pre = 4 if r4 & 0x8000 else 2
    num = ((regs[1 + s] & 0xFF) << 16) | regs[2 + s]
    den = ((regs[1 + s] >> 8) << 16) | regs[3 + s]
    if den == 0:
        den = 1 << 24
    mult = r6 & 0x1F or 1
    r_post, r_pre = r5 >> 8 or 1, r5 & 0xFF or 1
    fpd = fosc / r_pre * mult / r_post
    chdiv = (4 + ((r6 >> 8) & 3)) * (1 << ((r6 >> 10) & 7))
    vco = fpd * pre * (n + num / den)
    return {"powered": not r0 & 0x3000 and bool(r0 & 1), "set": "F2" if s else "F1",
            "hz": vco / chdiv, "vco_hz": vco, "chdiv": chdiv, "fosc": fosc,
            "tx": bool(r7 & 0x80), "rx": bool(r7 & 0x40), "fsk": bool(r8 & 0x0400)}


def rx_frequency(lo, if_hz):
    """The frequency a receiver with this first LO is listening on.

    The firmware (0x34B74) puts the LO above the signal below 300 MHz and from 448 to 455 MHz,
    and below it elsewhere.  The model sees only the LO, so it picks the candidate that rule
    would have produced; where both fit (LO between 300 MHz - IF and 300 MHz + IF) it takes the
    lower one, which is a guess.  Returns (hz, image_hz)."""
    low, high = lo - if_hz, lo + if_hz

    def lo_is_above(f):
        return f < 300e6 or 448e6 <= f <= 455e6
    if low > 0 and lo_is_above(low):
        return low, high
    if not lo_is_above(high):
        return high, low
    return (low, high) if low > 0 else (high, low)


class _Wav:
    """A WAV file as float mono at AUDIO_RATE, looping."""
    cache = {}

    @classmethod
    def load(cls, path):
        if path not in cls.cache:
            try:
                with wave.open(path, "rb") as w:
                    ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
                    raw = w.readframes(n)
                if width == 1:
                    x = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128) / 128
                elif width == 2:
                    x = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768
                else:
                    x = np.frombuffer(raw, dtype=np.uint8).reshape(-1, width)[:, -2:].copy().view("<i2").astype(np.float64).ravel() / 32768
                x = x.reshape(-1, ch).mean(axis=1)
                m = int(len(x) * AUDIO_RATE / rate)
                x = np.interp(np.arange(m) * rate / AUDIO_RATE, np.arange(len(x)), x) if m else np.zeros(1)
            except (OSError, wave.Error, EOFError, ValueError):
                x = np.zeros(1)
            cls.cache[path] = x
        return cls.cache[path]


class Receiver:
    def __init__(self, name):
        self.name = name
        self.regs = {}              # LMX2571 registers as last written
        self.pll = None             # lmx2571(regs)
        self.hz = None              # tuned frequency (kept while the synthesizer is powered down)
        self.lo_hz = None
        self.image_hz = None
        self.on = False
        self.dbm = -200.0           # power in the passband
        self.rssi_adc = 0
        self.noise_adc = 255
        self.signal = None          # strongest signal in the passband
        self.gate = False           # the firmware has this receiver's audio switched through
        self.volume = 0
        self.tx = False


class RfModel:
    # ---- CHOSEN constants (placeholders; see docs/rf-audio.md) ------------------------------
    CHANNEL_HZ = 7500.0         # half width of the flat part of the IF filter
    SKIRT_HZ = 5000.0           # then falling SKIRT_DB over this much
    SKIRT_DB = 60.0
    IMAGE_DB = 60.0             # image rejection
    NOISE_FLOOR_DBM = -127.0    # at and below this the discriminator gives full noise
    QUIET_DBM = -107.0          # at and above this full quieting
    NOISE_ADC = (0xD0, 0x18)    # squelch-noise reading with no signal, with full quieting
    RSSI_DBM = (-120.0, -90.0)  # antenna level giving the firmware's default first and full S-meter
    RSSI_ADC = (0x1C, 0x43)     # thresholds (alignment bytes [3], [4] of receiver A's default record)
    RSSI_IDLE = 0x08
    FM_FULL_DEV = 5000.0        # deviation that gives full-scale audio / that a full-scale mic gives
    POWER_POINTS = ((0x0B, 0.3), (0x98, 5.0))   # power DAC value -> watts (lowest and highest value seen
                                                # at 145 MHz taken as LOW1 and HIGH; power law between)
    SPEAKER_GAIN = 0.8
    NOISE_GAIN = 0.35
    TONE_DEV_HZ = 3000.0        # deviation credited to a firmware-generated tone (DTMF, 1750 Hz)

    def __init__(self, main, board, hook_da=True):
        self.m, self.board = main, board
        self.rx = {"A": Receiver("A"), "B": Receiver("B")}
        self.signals = []
        self.antenna = {"A": 0.0, "B": 0.0}
        self.now = 0.0
        self._out = np.zeros(0, dtype=np.int16)
        self._frac = 0.0
        self._n = 0                                  # speaker samples made so far (phase reference)
        self._rng = np.random.default_rng(1)
        self._mic = np.zeros(0)
        self._tx = {"tx": False}
        self._tx_sci1 = 0
        self._tx_digital = False
        self._da = {0: [], 1: []}                    # on-chip D/A samples since the last update
        self._da_tone = {0: None, 1: None}
        for name, words in board.pll.items():        # attached late: take what was already sent
            for v in words:
                self._pll_word(PLL_OF[name], v)
        self._chain = board.on_word
        board.on_word = self._on_word
        if hook_da:
            # Hook in the model, not in machine.py: see every sample the tone interrupt (0x299E)
            # writes to the on-chip D/A converter.
            main.cpu.hook(DADR0, DADR1 + 1)
            main.write_hooks[DADR0] = lambda old, new: self._da[0].append(new)
            main.write_hooks[DADR1] = lambda old, new: self._da[1].append(new)
        for r in self.rx.values():
            self._lock_pin(r)
        self._drive_adc()

    # ---- what MAIN sends ---------------------------------------------------------------------
    def _on_word(self, dev, nbits, value):
        if dev in PLL_OF and nbits == 24:
            self._pll_word(PLL_OF[dev], value)
            self._lock_pin(self.rx[PLL_OF[dev]])
        if self._chain:
            self._chain(dev, nbits, value)

    def _pll_word(self, name, value):
        r = self.rx[name]
        reg, data = (value >> 16) & 0x7F, value & 0xFFFF
        if value & 0x800000:                         # read-back request: not a write
            return
        if reg == 0 and data & 0x2000:               # RESET: every register to its power-on value
            r.regs = {0: data & ~0x2000 & ~0x0001}
            r.pll = None
            return
        r.regs[reg] = data
        if reg == 0:
            r.pll = lmx2571(r.regs)

    def _lock_pin(self, r):
        """MUXout is programmed as lock detect (R39 = 0x11FB).  The firmware reads the line on
        PE3 / PE2 and wants it LOW to carry on, so the line is taken to be "unlocked", active
        high.  Lock is immediate here (a real LMX2571 takes a few hundred microseconds)."""
        locked = bool(r.pll and r.pll["powered"])
        self.m.set_pin("E", LOCK_PIN[r.name], not locked)

    def _dac(self, key):
        chip, ch = key
        return self.board.dac.get((chip, DAC_ADDR[ch]), 0)

    def _latch(self, name):
        return self.board.latch.get(name, (0, 0))[1]

    # ---- the air -----------------------------------------------------------------------------
    def set_signals(self, signals):
        self.signals = [dict(s) for s in signals]

    def set_antenna(self, band, loss_db):
        self.antenna[band] = loss_db

    def _selectivity(self, offset):
        a = abs(offset)
        if a <= self.CHANNEL_HZ:
            return 0.0
        return min(120.0, (a - self.CHANNEL_HZ) / self.SKIRT_HZ * self.SKIRT_DB)

    def _listen(self, r):
        """Power in receiver r's passband and the strongest signal there."""
        r.dbm, r.signal = -200.0, None
        loss = self.antenna.get(r.name, 0.0)
        if not r.on or r.hz is None or loss is None:
            return
        total, best = 0.0, -1e9
        for s in self.signals:
            try:
                f, p = float(s["hz"]), float(s["dbm"]) - loss
            except (KeyError, TypeError, ValueError):
                continue
            lvl = max(p - self._selectivity(f - r.hz),
                      p - self.IMAGE_DB - self._selectivity(f - r.image_hz))
            if lvl < -180:
                continue
            total += 10 ** (lvl / 10)
            if lvl > best:
                best, r.signal = lvl, s
        if total > 0:
            r.dbm = 10 * math.log10(total)

    def _quieting(self, dbm):
        """0 = nothing but noise, 1 = full quieting."""
        return min(1.0, max(0.0, (dbm - self.NOISE_FLOOR_DBM) / (self.QUIET_DBM - self.NOISE_FLOOR_DBM)))

    def _drive_adc(self):
        for r in self.rx.values():
            if r.on:
                (d0, d1), (a0, a1) = self.RSSI_DBM, self.RSSI_ADC
                rssi = a0 + (r.dbm - d0) * (a1 - a0) / (d1 - d0)
                r.rssi_adc = int(min(255, max(self.RSSI_IDLE, round(rssi))))
                q = self._quieting(r.dbm)
                r.noise_adc = int(round(self.NOISE_ADC[0] + q * (self.NOISE_ADC[1] - self.NOISE_ADC[0])))
            else:                                    # receiver unpowered or transmitting
                r.rssi_adc, r.noise_adc = self.RSSI_IDLE, self.NOISE_ADC[0]
            self.m.analog[RSSI_AN[r.name]] = r.rssi_adc << 8
            self.m.analog[NOISE_AN[r.name]] = r.noise_adc << 8

    # ---- per step ----------------------------------------------------------------------------
    def update(self, now, dt):
        """Call once per Radio.step with the time at the end of the step and its length."""
        self.now = now
        port_i = self.m.port_out("I")[0]
        latch2 = self._latch("latch2")
        any_tx = None
        for r in self.rx.values():
            p = r.pll
            r.tx = bool(p and p["powered"] and p["tx"] and not p["rx"])
            r.on = bool(p and p["powered"] and p["rx"])
            if r.on:
                r.lo_hz = p["hz"]
                r.hz, r.image_hz = rx_frequency(p["hz"], IF_HZ[r.name])
            if r.tx:
                any_tx = r
            r.volume = self._dac(VOL_DAC[r.name])
        self.rx["A"].gate = bool(port_i & 0x02)      # PI1: follows receiver A's squelch (measured)
        self.rx["B"].gate = bool(latch2 & 0x0100)    # latch2 bit 8: follows receiver B's squelch (measured)
        if any_tx:                                   # one antenna, one PA: nothing is received
            for r in self.rx.values():
                r.on = False
        for r in self.rx.values():
            self._listen(r)
        self._drive_adc()
        self._tones()
        self._transmit(any_tx, dt)
        k = dt * AUDIO_RATE + self._frac
        n = int(k)
        self._frac = k - n
        if n:
            self._out = np.concatenate((self._out[-AUDIO_RATE:], self._speaker(n)))

    # ---- speaker -----------------------------------------------------------------------------
    def _demod(self, r, t):
        """What receiver r's discriminator puts out for sample times t (float, about +-1)."""
        n = len(t)
        noise = self._rng.standard_normal(n) * self.NOISE_GAIN
        s = r.signal
        if s is None:
            return noise
        q = self._quieting(r.dbm)
        mod = s.get("mod", "none")
        tone = float(s.get("tone_hz") or 1000.0)
        if mod == "fm":
            a = min(1.5, float(s.get("dev_hz") or 3000.0) / self.FM_FULL_DEV)
            x = a * np.sin(2 * np.pi * tone * t)
        elif mod == "am":
            # (the receiver's detector is not known to the model: it demodulates what is sent)
            x = float(s.get("depth") or 0.3) * np.sin(2 * np.pi * tone * t)
        elif mod == "file":
            w = _Wav.load(s.get("file") or "")
            idx = (self._n + np.arange(n)) % len(w)
            x = w[idx] * min(1.5, float(s.get("dev_hz") or 3000.0) / self.FM_FULL_DEV)
        elif mod == "c4fm":
            # PLACEHOLDER: no C4FM modem.  An FM discriminator on a C4FM signal gives a harsh
            # 4-level hiss; stand in with noise at symbol-rate bandwidth.
            sym = self._rng.choice(np.array([-1.0, -1 / 3, 1 / 3, 1.0]), size=n // 3 + 2)
            x = 0.55 * np.repeat(sym, 4)[:n]
        else:
            x = np.zeros(n)
        return q * x + (1 - q) * noise

    def _speaker(self, n):
        t = (self._n + np.arange(n)) / AUDIO_RATE
        out = np.zeros(n)
        for r in self.rx.values():
            if r.gate and r.on and r.volume:
                out += self._demod(r, t) * (r.volume / VOL_FULL)
        self._n += n
        return np.clip(out * self.SPEAKER_GAIN * 32767, -32767, 32767).astype(np.int16)

    def audio(self, n):
        """Remove and return up to n speaker samples (int16 mono at AUDIO_RATE)."""
        out, self._out = self._out[:n], self._out[n:]
        return out

    # ---- transmit ----------------------------------------------------------------------------
    def mic(self, samples):
        """Microphone samples (int16 array or bytes) for the coming step."""
        if isinstance(samples, (bytes, bytearray, memoryview)):
            samples = np.frombuffer(samples, dtype="<i2")
        x = np.asarray(samples, dtype=np.float64) / 32768.0
        self._mic = np.concatenate((self._mic, x))[-4096:]

    def _tones(self):
        """Frequency of what the firmware's tone interrupt is writing to DADR0 / DADR1."""
        tgra = (self.m.io[TPU1_TGRA] << 8) | self.m.io[TPU1_TGRA + 1]
        fs = PCLK / (tgra + 1) if tgra else 0.0
        for ch in (0, 1):
            v, self._da[ch] = self._da[ch], []
            tone = None
            if len(v) >= 32 and fs and max(v) - min(v) > 8:
                x = np.asarray(v, dtype=np.float64)
                x -= x.mean()
                spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
                k = int(np.argmax(spec[1:])) + 1
                if 1 <= k < len(spec) - 1:               # parabolic interpolation of the peak
                    a, b, c = spec[k - 1], spec[k], spec[k + 1]
                    k = k + 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else k
                tone = k * fs / len(v)
            self._da_tone[ch] = tone

    def _watts(self):
        d = self._dac(POWER_DAC)
        (d0, w0), (d1, w1) = self.POWER_POINTS
        if d <= 0:
            return 0.0
        k = math.log(w1 / w0) / math.log(d1 / d0)
        return round(w0 * (d / d0) ** k, 2)

    def _transmit(self, r, dt):
        if r is None:
            self._tx = {"tx": False}
            self._tx_sci1 = len(self.m.sci[1].tx_log)
            self._tx_digital = False
            return
        if len(self.m.sci[1].tx_log) != self._tx_sci1:   # frames going to the SCI1 device while keyed
            self._tx_digital = True
        mic_gain = self._dac(MIC_DAC) / 0x80 if self._dac(MIC_DAC) else 1.0
        x = self._mic[-int(0.25 * AUDIO_RATE):]
        peak = float(np.max(np.abs(x))) if len(x) else 0.0
        dev = min(1.0, peak * mic_gain) * self.FM_FULL_DEV
        tone = None
        if len(x) >= 512 and peak > 0.01:
            spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
            k = int(np.argmax(spec[1:])) + 1
            tone = round(k * AUDIO_RATE / len(x), 1)
        ctcss = None
        for ch in (1, 0):
            f = self._da_tone[ch]
            if f is None:
                continue
            if f < 300:
                ctcss = round(f, 1)
            else:
                tone = round(f, 1)
                dev = max(dev, self.TONE_DEV_HZ)
        self._tx = {"tx": True, "band": r.name, "hz": round(r.pll["hz"]), "watts": self._watts(),
                    "mode": "DN" if self._tx_digital else "FM",
                    "dev_hz": round(dev, 1), "tone_hz": tone, "ctcss_hz": ctcss}

    def tx_state(self):
        return dict(self._tx)

    # ---- debugging ---------------------------------------------------------------------------
    def receivers(self):
        out = {}
        for r in self.rx.values():
            p = r.pll
            out[r.name] = {
                "on": r.on, "tx": r.tx, "hz": round(r.hz) if r.hz else None,
                "lo_hz": round(r.lo_hz) if r.lo_hz else None,
                "ref_hz": round(p["fosc"]) if p else None,
                "mode": None,                         # the demodulator selection is not decoded
                "squelch_open": r.gate, "volume": r.volume,
                "rssi_dbm": round(r.dbm, 1) if r.dbm > -199 else None,
                "rssi_adc": r.rssi_adc, "noise_adc": r.noise_adc,
                "signal": (r.signal or {}).get("hz"),
            }
        return out

