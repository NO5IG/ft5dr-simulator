"""What hangs off the MAIN CPU's port pins, as far as the firmware shows it.

There is no schematic: every assignment here was read out of FT5D_MAIN_v1.21
(the README gives the addresses) and the chip names are inferences.  This
module decodes the bit-banged buses into words, stands in for the real-time
clock, and gives names to the keys and knobs.

    serial bus B     PB1 = clock, PB0 = data, MSB first, data taken on the rising edge
        PB5, PB4     chip selects (low during the word) of two 8-channel 8-bit DACs: 12-bit words,
                     4 address bits then 8 data bits
        PB3, PB7     latch strobes (low pulse after the word) of two 12-bit output expanders
        PB2          latch strobe of a 16-bit output expander
    PLL bus          PE2 = clock, PE3 = data, PE7 and PE6 = chip selects (low), 24-bit words
    real-time clock  PE5 = CE (high), PB1 = clock, PE4 = data (both directions); Seiko S-35190A commands
    PB6              high from power-on until just before software standby: power hold
"""
import collections

DAC_CS = {5: "dacA", 4: "dacB"}
LATCHES = {3: "latch3", 7: "latch7", 2: "latch2"}
PLL_CS = {7: "pllA", 6: "pllB"}

# Keys read by MAIN.  PD0-PD6 are pulled up (PDPCR = 0x7F) and a pressed key reads 0.  The number is
# the key code the scanner at 0x109C6 produces.  The legends were found by pressing each input on
# the VFO screen with both firmwares running and comparing the LCD with the manual (README, "Keys").
KEY_CODES = {"PD0": 0x12,    # BACK    leaves the GM screen, the function menu and the Setup Menu
             "PD1": 0x1A,    # PMG     hold: registers the frequency and opens the PMG screen
             "PD2": 0x0E,    # V/M     VFO <-> memory mode; hold: memory write screen
             "PD3": 0x0A,    # GM/X    opens the GM screen
             "PD4": 0x0D,    # BAND    145 -> 174 -> 222 MHz
             "PD5": 0x11,    # A/B     operating band A <-> B; hold: dual <-> mono band
             "PD6": 0x0C}    # F MENU  function menu; hold: Setup Menu
KEY_NAMES = {"PD0": "BACK", "PD1": "PMG", "PD2": "V/M", "PD3": "GM/X", "PD4": "BAND", "PD5": "A/B",
             "PD6": "F MENU"}
# Other switch inputs, each with its own debounce state machine (addresses in the README):
# name -> (port, bit, level while pressed / active).
#   PF7  PTT, high while pressed (0x1068E)
#   PF4  MONI/T-CALL, low while pressed (0x10786): squelch of both bands opens while it is low
#   PF5  SQL, low while pressed (0x10A0A): the VOL bar becomes the SQL bar
#   P20  copied to bit 3 of the 16-bit expander (0x3B4E8); inferred: MIC/SP jack switch, high = no plug
#   P36  starts the P37 / AN1 state machine at 0x4125E when low; inferred: external DC present
SWITCHES = {"PF4": ("F", 4, 0), "PF5": ("F", 5, 0), "PF7": ("F", 7, 1), "P20": ("2", 0, 0), "P36": ("3", 6, 0)}
# Rotary encoders: phase A interrupts on every edge, phase B is read in the handler.
# Measured with both firmwares running: IRQ7/PF3 moves the VOL bar, IRQ10/PF1 the frequency.
ENCODERS = {"vol": (7, ("F", 3)), "dial": (10, ("F", 1))}


def _bcd(n):
    return (n // 10) << 4 | n % 10


def _rev8(v):
    return int(f"{v:08b}"[::-1], 2)


class RTC:
    """Seiko S-35190A style 3-wire clock.  A command byte 0110 ccc r arrives MSB first; the data
    bytes that follow go LSB first.  ccc = 010 is year, month, day, weekday, hour, minute, second."""

    def __init__(self, board):
        self.board = board
        self.epoch = (2026, 1, 1, 4, 12, 0, 0)      # year month day weekday hour minute second at t = 0
        self.status = [0x40, 0x00]                  # status 1: 24-hour mode
        self.regs = {}
        self.ce = 0
        self.log = []                               # (command byte, bytes written or read)
        self._reset()

    def _reset(self):
        self.nbits, self.cmd, self.shift, self.out, self.data = 0, None, 0, [], bytearray()

    def now(self):
        y, mo, d, wd, h, mi, s = self.epoch
        t = int(self.board.m.now) + s + 60 * (mi + 60 * h)
        days, t = divmod(t, 86400)
        return [_bcd(y % 100), _bcd(mo), _bcd(d + days), (wd + days) % 7,
                _bcd(t // 3600), _bcd(t // 60 % 60), _bcd(t % 60)]      # (days do not carry into months)

    def select(self, ce):
        if self.ce and not ce and self.cmd is not None:
            self.log.append((self.cmd, bytes(self.data)))
        self.ce = ce
        self._reset()
        self.board.m.set_pin("E", 4, 1)

    def _read_data(self):
        c = (self.cmd >> 1) & 7
        if c == 2:
            return self.now()
        if c == 3:
            return self.now()[4:]
        if c in (0, 1):
            return [self.status[c]]
        return list(self.regs.get(c, b"\0\0\0"))

    def clock(self, rising, data_in):
        if rising:
            if self.cmd is None:
                self.shift = (self.shift << 1) | data_in
                self.nbits += 1
                if self.nbits == 8:
                    self.cmd, self.nbits, self.shift = self.shift, 0, 0
                    if self.cmd & 1:
                        self.out = [b >> i & 1 for b in self._read_data() for i in range(8)]
            elif not self.cmd & 1:
                self.shift |= data_in << self.nbits
                self.nbits += 1
                if self.nbits == 8:
                    self.data.append(self.shift)
                    self.nbits, self.shift = 0, 0
                    c = (self.cmd >> 1) & 7
                    if c in (0, 1):
                        self.status[c] = self.data[-1]
                    elif c >= 4:
                        self.regs[c] = bytes(self.data)
        elif self.cmd is not None and self.cmd & 1:     # falling edge: put out the next bit
            bit = self.out.pop(0) if self.out else 1
            self.data.append(bit)
            self.board.m.set_pin("E", 4, bit)


class Board:
    def __init__(self, machine, verbose=False):
        self.m = machine
        self.verbose = verbose
        self.bits = []                      # bits shifted on bus B since the last strobe
        self.dac = {}                       # (chip, 4 address bits as sent) -> 8 data bits as sent
        self.latch = {}                     # name -> (number of bits, value)
        self.pll = {name: collections.deque(maxlen=64) for name in PLL_CS.values()}
        self.pll_bits = []
        self.history = collections.deque(maxlen=4096)     # (time, device, nbits, value)
        self.power_hold = 0
        self.rtc = RTC(self)
        self.on_word = None                 # callback(device, nbits, value)
        machine.on_port("B", self._pb)
        machine.on_port("E", self._pe)
        # PE3 (band A) and PE2 (band B) are read as inputs between PLL words (0x31A28, 0x338E0).
        # High sets bit 3 of the band's status byte (record + 0x8F) and the receiver never gets as
        # far as its squelch and S-meter; low lets it run.  Inferred: PLL unlock, active high.
        machine.set_pin("E", 3, 0)
        machine.set_pin("E", 2, 0)
        # PA7 (band A) and P23 (band B) are read by the receive state machines while the band's
        # mode is AMS (0x31C46 / 0x31D26, 0x33BD2 / 0x33C94): high restarts a 250 ms timer and
        # keeps the receiver's analogue audio switched off, so with these floating high no FM
        # signal is ever heard.  Inferred: "digital signal detected" from the C4FM modem.  Low here.
        machine.set_pin("A", 7, 0)
        machine.set_pin("2", 3, 0)
        # No signal: noise level high (AN2 band A, AN4 band B: squelch closed), S-meter voltage
        # zero (AN3 band A, AN5 band B).  See the README for how the firmware uses them.
        machine.analog[2] = machine.analog[4] = 0xFF00
        machine.analog[3] = machine.analog[5] = 0x0000

    # ---- outputs ------------------------------------------------------
    def _emit(self, dev, bits):
        n, v = len(bits), int("".join(map(str, bits)) or "0", 2)
        self.history.append((self.m.now, dev, n, v))
        if dev in DAC_CS.values() and n == 12:
            self.dac[(dev, v >> 8)] = v & 0xFF
        elif dev in LATCHES.values():
            self.latch[dev] = (n, v)
        elif dev in self.pll:
            self.pll[dev].append(v)
        if self.verbose:
            print(f"[board t={self.m.now:.4f}] {dev} [{n}] {v:0{(n + 3) // 4}x}")
        if self.on_word:
            self.on_word(dev, n, v)

    def _pb(self, old, new):
        ch = old ^ new
        self.power_hold = new >> 6 & 1
        if ch & 0x02:
            rising = new >> 1 & 1
            if self.rtc.ce:
                self.rtc.clock(rising, self.m.port_out("E")[0] >> 4 & 1)
            elif rising:
                self.bits.append(new & 1)
        for bit, name in DAC_CS.items():
            if ch >> bit & 1:
                if new >> bit & 1 and self.bits:
                    self._emit(name, self.bits)
                self.bits = []
        for bit, name in LATCHES.items():
            if ch >> bit & 1 and not new >> bit & 1 and self.bits:
                self._emit(name, self.bits)
                self.bits = []

    def _pe(self, old, new):
        ch = old ^ new
        if ch & 0x20:
            self.rtc.select(new >> 5 & 1)
        if ch & 0x04 and new & 0x04:
            self.pll_bits.append(new >> 3 & 1)
        for bit, name in PLL_CS.items():
            if ch >> bit & 1:
                if new >> bit & 1 and self.pll_bits:
                    self._emit(name, self.pll_bits)
                self.pll_bits = []

    def codec_writes(self):
        """(register, value) writes to the I2C device at 0x30 on PH6/PH7, oldest first
        (register 0 selects the page)."""
        import ctypes
        lib = self.m.cpu.lib
        n = ctypes.c_ulong.in_dll(lib, "h8_i2cdev_writes").value
        log = (ctypes.c_ushort * 4096).in_dll(lib, "h8_i2cdev_log")
        return [(log[i % 4096] >> 8, log[i % 4096] & 0xFF) for i in range(max(0, n - 4096), n)]

    def reset(self):
        """Forget half-received words and what the chips held (the supply was removed)."""
        self.bits, self.pll_bits = [], []
        self.dac.clear()
        self.latch.clear()
        for q in self.pll.values():
            q.clear()
        self.power_hold = 0
        self.rtc.ce = 0
        self.rtc._reset()

    # ---- indicators ---------------------------------------------------
    def leds(self):
        """The two TX/BUSY indicators as (red, green, blue) booleans per band.

        Band A is on port I: PI0 red, PI1 green, PI2 blue (0x32FC4, 0x33060, 0x33068).  Band B is
        on the 16-bit expander: bit 11 red, bit 8 green, bit 10 blue (0x348FA, 0x34982, 0x3498A).
        Measured: an open FM squelch sets PI1 / bit 8, transmitting on band A sets PI0.  That the
        third line is the blue (C4FM) LED follows from the manual's three colours; it was not seen lit.

        "LIGHT" is the white LED: touching [LED LIGHT] in the function menu raises PI3 and bit 9
        of the expander together, touching it again drops both (measured)."""
        pi = self.m.port_out("I")[0]
        l2 = self.latch.get("latch2", (16, 0))[1]
        return {"A": (bool(pi & 1), bool(pi & 2), bool(pi & 4)),
                "B": (bool(l2 >> 11 & 1), bool(l2 >> 8 & 1), bool(l2 >> 10 & 1)),
                "LIGHT": bool(pi & 8)}

    def backlight(self):
        """LCD lamp drive, 0..1: channel 2 of DAC A (address nibble 4 as sent, RAM copy FFA99F).
        The firmware loads it from a six-entry table indexed by the LCD BRIGHTNESS setting
        (0x3C46: 28 50 78 A0 C8 FF) and drops it to 0x3C when the lamp timer runs out (0x168D0)."""
        return self.dac.get(("dacA", 4), 0) / 255.0

    # ---- inputs -------------------------------------------------------
    def key(self, name, down):
        """Press or release a key: "POWER", one of KEY_CODES ("PD0".."PD6") or of SWITCHES."""
        if name == "POWER":
            self.m.power_key(down)
        elif name in KEY_CODES:
            self.m.set_pin("D", int(name[2]), not down)
        else:
            port, bit, active = SWITCHES[name]
            self.m.set_pin(port, bit, active if down else not active)

    def turn(self, name, steps, gap=0.03):
        """Turn an encoder by `steps` edges of phase A.  The handlers (0x2A18 for IRQ7, 0x2AAE for
        IRQ10) flip the edge they wait for each time and read phase B: a rising edge with B high, or
        a falling edge with B low, gives code 0x80, the opposite 0x81.  Positive steps produce 0x80,
        which lowers the volume ("vol") or the frequency ("dial")."""
        irq, (port, bit) = ENCODERS[name]
        m = self.m
        for _ in range(abs(steps)):
            a = m.irq_pins >> irq & 1
            m.set_pin(port, bit, (not a) if steps > 0 else a)
            m.irq_pin(irq, not a)
            m.run(gap)                                 # the handler ignores edges for 4 ticks (20 ms)
