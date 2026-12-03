"""Behavioural stand-in for the FT5DR's RF and audio hardware.

None of this hardware is a processor, so it cannot be emulated; it is modelled from the outside,
driven only by what the real MAIN firmware does to its pins (docs/rf-audio.md gives the firmware
addresses behind every statement):

  * the two LMX2571 synthesizers' register words (Board "pllA"/"pllB") give each receiver's local
    oscillator, whether it is powered, and the transmit frequency;
  * PA2 switches the speaker amplifier on; latch3 bit 1 and latch7 bit 1 (low = on) switch receiver
    A's and B's audio through to it; D/A converter "dacA" channels 3 and 2 are their volume;
    "dacB" channel 2 is the transmit power reference;
  * 8-bit timer TMR2/3 puts the beeps on the TMO3 pin as a square wave; the on-chip D/A
    (DADR0/DADR1) carries the firmware's sine tones (DTMF, tone call, CTCSS).  Both are mixed into
    the speaker while the amplifier is on.

and it drives what the firmware reads back:

  * AN3 / AN5   signal strength of receiver A / B   (S-meter)
  * AN2 / AN4   squelch noise of receiver A / B     (low = quiet = squelch opens)
  * PE3 / PE2   "synthesizer not locked" of A / B   (must be low or the firmware stops receiving)
  * PA7 / P23   "digital signal" of A / B           (must be low or, with AMS on, the firmware keeps
                                                     the receiver's analogue audio switched off)

Interface (see the bottom of docs/rf-audio.md for how Radio should call it):

    rf = RfModel(main_machine, board)
    rf.set_signals([{hz, dbm, mod, tone_hz, dev_hz, depth, file}, ...])
    rf.set_antenna("A", loss_db or None)
    rf.mic(int16 samples)            # before the step they belong to
    rf.update(now, dt)               # once per Radio.step, after the CPUs ran
    rf.audio(n) -> int16 array       # up to n speaker samples, 16 kHz mono
    rf.tx_state() -> dict            # RadioAPI.tx_state
    rf.tx_envelope() -> list         # (time, carrier on) transitions since the last call
    rf.tone_envelope() -> list       # (time, on) of the firmware's two-tone generator (DTMF, MCW)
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

# Inputs the firmware takes as "this is a digital (C4FM) signal" while the band's mode is AMS
# (FF8D20 / FF8DD5 = 2): high keeps the analogue audio off and restarts a 250 ms hold-off
# (0x31C30 / 0x31D1E for A, 0x33BBC / 0x33C8C for B).  port name, bit.
DIGITAL_PIN = {"A": ("A", 7), "B": ("2", 3)}
AMP_PORT, AMP_BIT = "A", 2              # PA2: speaker amplifier on (audio state machine 0x3B4C0)
# PI7: the transmit line.  The firmware raises it first of all on PTT (0x39AE8), drops it first of
# all on release with the power DAC still up (0x24508), and its own synthesizer code reads the
# latch back as "transmitting" (0x3A0EA, 0x3A34A).  INFERRED: transmit supply / antenna switch.
TX_PORT, TX_BIT = "I", 7
MUTE_LATCH = {"A": "latch3", "B": "latch7"}     # bit 1 high = this receiver's audio muted
MUTE_BIT = 0x002
BEEP_LATCH, BEEP_LOUD = "latch2", 0x0010        # 0x3A85C: inverse of setting FF8996 bit 0

DADR0, DADR1 = 0xFFFF68, 0xFFFF69       # on-chip D/A data registers
TPU1_TGRA = 0xFFFFD8
# 8-bit timer unit 1 (TMR_2 / TMR_3), which the firmware cascades into one 16-bit counter:
# TCR_2 = 0x0C (counts TCNT_3 overflows, cleared by compare match A), TCR_3 = 0x02 (P-phi / 64).
TMR_TCR2, TMR_TCR3, TMR_TCSR3 = 0xFFFEC0, 0xFFFEC1, 0xFFFEC3
TMR_TCORA2, TMR_TCORA3, TMR_TCCR3 = 0xFFFEC4, 0xFFFEC5, 0xFFFECB
TMR_PRESCALE = {(1, 0): 8, (1, 1): 2, (2, 0): 64, (2, 1): 32, (3, 0): 8192, (3, 1): 1024}

OVERSAMPLE = 4                          # the beep's square wave is made at 64 kHz and filtered down
_FIR_N = 63
_k = np.arange(_FIR_N) - (_FIR_N - 1) / 2
_FIR = np.sinc(2 * 7000.0 / (AUDIO_RATE * OVERSAMPLE) * _k) * np.hamming(_FIR_N)
_FIR /= _FIR.sum()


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
        self.busy = False           # the firmware shows the squelch open (BUSY indicator)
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
    BEEP_GAIN = (0.04, 0.1)     # beep square wave at the speaker, of full scale: level bit low, high
    TONE_GAIN = 0.25            # full-swing on-chip D/A at the speaker (sidetone)
    TONE_HIGHPASS_HZ = 300.0    # the beep / tone path is AC coupled (also keeps CTCSS out)
    DIGITAL_QUIETING = 0.5      # a C4FM signal this far out of the noise raises the "digital" line
    DA_DELAY = 6                # D/A samples held back, to ride out the jitter of their arrival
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
        self._t_audio = 0.0                          # time of the next speaker sample
        self._n = 0                                  # speaker samples made so far (phase reference)
        self._rng = np.random.default_rng(1)
        self._mic = np.zeros(0)
        self._tx = {"tx": False}
        self._carrier = False                        # RF is leaving the PA (see _carrier_now)
        self._env = []                               # (time, carrier) transitions not yet collected
        self._tone_env = []                          # (time, on): the D/A channel 0 tone generator
        self._tone_on, self._tone_last = False, -1.0
        self._tx_sci1 = 0
        self._tx_digital = False
        self._da = {0: [], 1: []}                    # on-chip D/A samples since the last update
        self._da_tone = {0: None, 1: None}
        self._daq = {0: np.zeros(0), 1: np.zeros(0)}  # D/A samples not yet played (+-1), with 2 of history
        self._dapos = {0: None, 1: None}             # read position in _daq (None: idle)
        self._dalast = {0: 0.0, 1: 0.0}
        self._notes = []                             # beeps: [t_on, t_off or None, breakpoints, integral, loud]
        self._fir_tail = np.zeros(_FIR_N - 1)
        self._hp = (0.0, 0.0)                        # high-pass state: last input, last output
        self._amp = [(-1.0, bool(main.port_out(AMP_PORT)[0] >> AMP_BIT & 1))]   # (time, on), oldest first
        for name, words in board.pll.items():        # attached late: take what was already sent
            for v in words:
                self._pll_word(PLL_OF[name], v)
        self._chain = board.on_word
        board.on_word = self._on_word
        if hook_da:
            # Hook in the model, not in machine.py: see every sample the tone interrupt (0x299E)
            # writes to the on-chip D/A converter.
            main.cpu.hook(DADR0, DADR1 + 1)
            main.write_hooks[DADR0] = self._da0_write
            main.write_hooks[DADR1] = lambda old, new: self._da[1].append(new)
            # The beep: every start and stop is a write to TMR_3's TCSR (output select bits).
            main.cpu.hook(TMR_TCSR3)
            main.write_hooks[TMR_TCSR3] = self._tcsr3
            prev = main.port_hooks.get(AMP_PORT)

            def amp(old, new):
                if (old ^ new) >> AMP_BIT & 1:
                    self._amp.append((self.m.now, bool(new >> AMP_BIT & 1)))
                if prev:
                    prev(old, new)
            main.on_port(AMP_PORT, amp)
            prev_tx = main.port_hooks.get(TX_PORT)

            def tx_line(old, new):
                if (old ^ new) >> TX_BIT & 1:
                    self._keying()
                if prev_tx:
                    prev_tx(old, new)
            main.on_port(TX_PORT, tx_line)
        for r in self.rx.values():
            self._lock_pin(r)
            self._digital_pin(r)
        self._drive_adc()

    # ---- what MAIN sends ---------------------------------------------------------------------
    def _on_word(self, dev, nbits, value):
        if dev in PLL_OF and nbits == 24:
            self._pll_word(PLL_OF[dev], value)
            self._lock_pin(self.rx[PLL_OF[dev]])
            self._keying()
        elif dev == POWER_DAC[0] and nbits == 12:
            self._keying()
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
        s = 16 if r.regs.get(0, 0) & 0x0040 else 0   # the register set in use: F2 (R17..R24) or F1
        if reg == 0:
            r.pll = lmx2571(r.regs)
        elif r.pll and reg in (7 + s, 8 + s):        # output buffers and FSK_EN act when written
            r.pll = dict(r.pll, tx=bool(r.regs[7 + s] & 0x80), rx=bool(r.regs[7 + s] & 0x40),
                         fsk=bool(r.regs.get(8 + s, 0) & 0x0400))

    def _tx_line(self):
        return bool(self.m.port_out(TX_PORT)[0] >> TX_BIT & 1)

    def _carrier_now(self):
        """Whether RF is leaving the PA, by the three things the firmware itself uses to switch it:
        a synthesizer powered with its transmit buffer on (and the receive buffer off), the
        transmit line PI7 high, and a power reference above zero on dacB channel 2."""
        if not self._tx_line() or not self._dac(POWER_DAC):
            return False
        return any(r.pll and r.pll["powered"] and r.pll["tx"] and not r.pll["rx"] for r in self.rx.values())

    def _keying(self):
        """Called at every write that can switch the carrier: note a transition with the
        firmware's time at that moment (Machine.now moves in steps of one Machine.step, 0.25 ms)."""
        c = self._carrier_now()
        if c != self._carrier:
            self._carrier = c
            self._env.append((self.m.now, c))
            del self._env[:-20000]

    TONE_GAP = 1e-3             # D/A channel 0 samples further apart than this are separate tones

    def _da0_write(self, old, new):
        """A sample for D/A channel 0 (the two-tone generator: DTMF, and the tone of an MCW
        mod).  Besides keeping it for the audio, note when a run of samples starts and ends:
        the tone interrupt writes one every 1 / 6552 s while the generator is enabled."""
        self._da[0].append(new)
        now = self.m.now
        if self._tone_on and now - self._tone_last > self.TONE_GAP:
            self._tone_on = False
            self._tone_env.append((self._tone_last, False))
        if not self._tone_on:
            if now - self._tone_last <= self.TONE_GAP:   # the second sample of a run
                self._tone_on = True
                self._tone_env.append((self._tone_start, True))
                del self._tone_env[:-20000]
            else:
                self._tone_start = now
        self._tone_last = now

    def _lock_pin(self, r):
        """MUXout is programmed as lock detect (R39 = 0x11FB).  The firmware reads the line on
        PE3 / PE2 and wants it LOW to carry on, so the line is taken to be "unlocked", active
        high.  Lock is immediate here (a real LMX2571 takes a few hundred microseconds)."""
        locked = bool(r.pll and r.pll["powered"])
        self.m.set_pin("E", LOCK_PIN[r.name], not locked)

    def _digital_pin(self, r):
        """INFERRED: PA7 / P23 come from the C4FM modem and say "this receiver has a digital
        signal".  All the firmware shows is that, in AMS, high keeps the analogue audio off.  The
        model raises the line for a `c4fm` signal that is well out of the noise and leaves it low
        otherwise, so FM and AM are heard; nothing decodes C4FM, so such a signal is silent in AMS."""
        s = r.signal
        dig = bool(r.on and s is not None and s.get("mod") == "c4fm"
                   and self._quieting(r.dbm) >= self.DIGITAL_QUIETING)
        self.m.set_pin(*DIGITAL_PIN[r.name], dig)

    def _dac(self, key):
        chip, ch = key
        return self.board.dac.get((chip, DAC_ADDR[ch]), 0)

    def _latch(self, name):
        return self.board.latch.get(name, (0, 0))[1]

    def _tcsr3(self, old, new):
        """TMR_3's TCSR was written.  Output select OS1:0 = 3 makes the TMO3 pin toggle at compare
        match A: a beep starts (0x3A984, after TCORA is loaded and TCNT cleared); 0 ends it."""
        now, io = self.m.now, self.m.io
        if self._notes and self._notes[-1][1] is None:
            self._notes[-1][1] = now
        if new & 3 != 3:
            return
        div = TMR_PRESCALE.get((io[TMR_TCR3] & 7, io[TMR_TCCR3] & 3))
        if not div or io[TMR_TCR2] & 0x1F != 0x0C:       # not the cascade the firmware sets up
            return
        hi, lo = io[TMR_TCORA2], io[TMR_TCORA3]
        period = (hi << 8 | lo) + 1                      # counts from clear to clear
        # In the cascade TMO3 follows the low byte: it toggles whenever TCNT_3 = TCORA_3, that is
        # hi + 1 times per period (once, giving a 50 % square wave, for every note the firmware
        # plays: they all have hi = 0).  One breakpoint per toggle over two periods, in seconds,
        # and the running integral of the +-1 wave there.
        tog = np.array([lo + 1 + 256 * k + p for p in (0, period) for k in range(hi + 1)], dtype=np.float64)
        bp = np.concatenate(([0.0], tog)) * div / PCLK
        level = np.where(np.arange(len(tog)) % 2 == 0, -1.0, 1.0)
        integral = np.concatenate(([0.0], np.cumsum(level * np.diff(bp))))
        self._notes.append([now, None, bp, integral, bool(self._latch(BEEP_LATCH) & BEEP_LOUD)])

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
        # Radio.step runs in whole slices, so the time that really passed can be a slice more than
        # was asked for; the speaker samples follow the clock, not the request.
        if abs(now - self.now - dt) < 1e-3:
            dt = now - self.now
        self.now = now
        port_i = self.m.port_out("I")[0]
        latch2 = self._latch("latch2")
        any_tx = None
        self._keying()                               # (a reset, or a write no hook saw)
        for r in self.rx.values():
            p = r.pll
            # Transmitting: the set in use has the receive buffer off and either the transmit
            # buffer on or the transmit line up (so a carrier keyed by the buffer stays "tx").
            r.tx = bool(p and p["powered"] and not p["rx"] and (p["tx"] or self._tx_line()))
            r.on = bool(p and p["powered"] and p["rx"])
            if r.on:
                r.lo_hz = p["hz"]
                r.hz, r.image_hz = rx_frequency(p["hz"], IF_HZ[r.name])
            if r.tx:
                any_tx = r
            r.volume = self._dac(VOL_DAC[r.name])
            # The receiver's audio reaches the amplifier while its mute bit is low (measured: the
            # bit drops when the firmware's audio state machine wants this receiver heard).
            mute = self.board.latch.get(MUTE_LATCH[r.name])
            r.gate = bool(mute and not mute[1] & MUTE_BIT)
        self.rx["A"].busy = bool(port_i & 0x02)      # PI1, the green LED: receiver A's squelch is open
        self.rx["B"].busy = bool(latch2 & 0x0100)    # latch2 bit 8, likewise for B
        if any_tx:                                   # one antenna, one PA: nothing is received
            for r in self.rx.values():
                r.on = False
        for r in self.rx.values():
            self._listen(r)
            self._digital_pin(r)
        self._drive_adc()
        self._tones()
        self._transmit(any_tx, dt)
        k = dt * AUDIO_RATE + self._frac
        n = int(k)
        self._frac = k - n
        if abs(self._t_audio - (now - k / AUDIO_RATE)) > 2e-3:
            self._t_audio = now - k / AUDIO_RATE
        if n:
            self._out = np.concatenate((self._out[-AUDIO_RATE:], self._speaker(n, self._t_audio)))
            self._t_audio += n / AUDIO_RATE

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

    def _beeps(self, n, t0):
        """The TMO3 square wave for n speaker samples from time t0: averaged over each 1/64000 s
        (exactly, from the wave's integral), low-pass filtered and decimated to AUDIO_RATE."""
        m = n * OVERSAMPLE
        t1 = t0 + n / AUDIO_RATE
        if self._notes and self._notes[-1][1] is None and self.m.io[TMR_TCSR3] & 3 != 3:
            self._notes[-1][1] = self.now            # ended without a write: the chip was reset
        x = None
        for t_on, t_off, bp, integral, loud in self._notes:
            if t_on >= t1:
                continue
            if x is None:
                x = np.zeros(m)
                edges = t0 + np.arange(m + 1) / (AUDIO_RATE * OVERSAMPLE)
            c = np.clip(edges, t_on, t1 if t_off is None else min(t_off, t1)) - t_on
            whole, part = np.divmod(c, bp[-1])
            area = whole * integral[-1] + np.interp(part, bp, integral)
            x += np.diff(area) * (AUDIO_RATE * OVERSAMPLE) * self.BEEP_GAIN[loud]
        self._notes = [k for k in self._notes if k[1] is None or k[1] > t1]
        if x is None:
            if not self._fir_tail.any():
                return np.zeros(n)
            x = np.zeros(m)
        buf = np.concatenate((self._fir_tail, x))
        self._fir_tail = buf[-(_FIR_N - 1):]
        return np.convolve(buf, _FIR, mode="valid")[::OVERSAMPLE]

    def _da_audio(self, ch, new, n, fs):
        """n speaker samples of on-chip D/A channel `ch`, given the bytes written to it during
        this step.  The firmware writes one sample per TPU1 interrupt, so they are `1 / fs` apart
        whatever the time of each write looked like from here; they are read back DA_DELAY
        samples late with cubic interpolation.  When they stop coming the output holds."""
        q, pos = self._daq[ch], self._dapos[ch]
        if new:
            v = (np.asarray(new, dtype=np.float64) - 128.0) / 128.0
            if pos is None:                          # a tone starts: lead in from the resting level
                q, pos = np.concatenate((np.full(self.DA_DELAY + 2, self._dalast[ch]), v)), 1.0
            else:
                q = np.concatenate((q, v))
        if pos is None or not fs:
            self._daq[ch], self._dapos[ch] = np.zeros(0), None
            return np.full(n, self._dalast[ch])
        p = np.minimum(pos + fs / AUDIO_RATE * np.arange(n + 1), len(q) - 1.0)
        i = np.floor(p[:n]).astype(int)
        f = p[:n] - i
        a, b = q[np.maximum(i - 1, 0)], q[i]
        c, d = q[np.minimum(i + 1, len(q) - 1)], q[np.minimum(i + 2, len(q) - 1)]
        y = b + 0.5 * f * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a)))   # Catmull-Rom
        self._dalast[ch] = float(q[-1]) if p[n] >= len(q) - 1 else float(y[-1])
        if p[n] >= len(q) - 1 and not new:           # played out and nothing more came
            self._daq[ch], self._dapos[ch] = np.zeros(0), None
        else:
            drop = max(int(p[n]) - 1, 0)             # keep one sample of history for the interpolation
            self._daq[ch], self._dapos[ch] = q[drop:], float(p[n] - drop)
        return y

    def _amp_gate(self, n, t0):
        """Whether the speaker amplifier (PA2) is on, per speaker sample."""
        t1 = t0 + n / AUDIO_RATE
        ev = self._amp
        while len(ev) > 1 and ev[1][0] <= t0:
            ev.pop(0)
        if len(ev) == 1 or ev[1][0] >= t1:
            return np.full(n, ev[0][1])
        t = t0 + np.arange(n) / AUDIO_RATE
        idx = np.searchsorted(np.array([e[0] for e in ev[1:]]), t, side="right")
        return np.array([e[1] for e in ev])[idx]

    def _speaker(self, n, t0):
        t = (self._n + np.arange(n)) / AUDIO_RATE
        out = np.zeros(n)
        for r in self.rx.values():
            if r.gate and r.on and r.volume:
                out += self._demod(r, t) * (r.volume / VOL_FULL) * self.SPEAKER_GAIN
        # the firmware's own sounds: beeps (TMO3) and the on-chip D/A, AC coupled
        tone = self._beeps(n, t0)
        for ch in (0, 1):
            tone = tone + self._da_audio(ch, self._da_new[ch], n, self._da_fs) * self.TONE_GAIN
        x0, y0 = self._hp
        if tone.any() or abs(y0) > 1e-6 or x0:
            a = 1.0 / (1.0 + 2 * np.pi * self.TONE_HIGHPASS_HZ / AUDIO_RATE)
            # y[i] = a * (y[i-1] + x[i] - x[i-1])
            y = np.empty(n)
            for i, d in enumerate(np.diff(np.concatenate(([x0], tone))).tolist()):
                y0 = y[i] = a * (y0 + d)
            self._hp = (float(tone[-1]), float(y0))
            out += y
        self._n += n
        out = np.where(self._amp_gate(n, t0), out, 0.0)
        return np.clip(out * 32767, -32767, 32767).astype(np.int16)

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
        self._da_fs = fs
        self._da_new = {}
        for ch in (0, 1):
            v, self._da[ch] = self._da[ch], []
            self._da_new[ch] = v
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
        # Mic-gain DAC: 0x80 is the default setting.  0 mutes (the firmware's DTMF sequencer does
        # that, 0x3B056); a channel never written counts as the default.
        g = self.board.dac.get((MIC_DAC[0], DAC_ADDR[MIC_DAC[1]]))
        mic_gain = 1.0 if g is None else g / 0x80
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
        if not r.pll["fsk"]:                             # FSK_EN clear: nothing reaches the modulator
            dev, tone, ctcss = 0.0, None, None
        self._tx = {"tx": True, "band": r.name, "hz": round(r.pll["hz"]), "watts": self._watts(),
                    "mode": "DN" if self._tx_digital else "FM",
                    "dev_hz": round(dev, 1), "tone_hz": tone, "ctcss_hz": ctcss}

    def tx_state(self):
        """{"tx": False}, or the transmitter's state.  "carrier" is read at the moment of the call:
        True while RF is leaving the PA (_carrier_now), False while the firmware is in transmit
        with the carrier keyed off; "watts" is what the power DAC asks for."""
        if not self._tx["tx"]:
            return {"tx": False}
        return dict(self._tx, carrier=self._carrier_now())

    def tx_envelope(self):
        """Remove and return the carrier's transitions since the last call: (time, on) pairs in
        order, each stamped with the firmware's clock at the pin, DAC or synthesizer write that
        made it (not at update())."""
        out, self._env = self._env, []
        return out

    def tone_envelope(self):
        """Remove and return the on / off transitions of the firmware's two-tone generator (the
        samples it writes to D/A channel 0: DTMF digits, or a keyed MCW tone) since the last
        call: (time, on) pairs like tx_envelope().  A tone counts as ended once no sample has
        come for TONE_GAP; the transition carries the time of its last sample."""
        if self._tone_on and self.m.now - self._tone_last > self.TONE_GAP:
            self._tone_on = False
            self._tone_env.append((self._tone_last, False))
        out, self._tone_env = self._tone_env, []
        return out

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
                "squelch_open": r.busy, "audio": bool(r.gate and r.on and self._amp[-1][1]),
                "volume": r.volume,
                "rssi_dbm": round(r.dbm, 1) if r.dbm > -199 else None,
                "rssi_adc": r.rssi_adc, "noise_adc": r.noise_adc,
                "signal": (r.signal or {}).get("hz"),
            }
        return out

