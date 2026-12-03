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

# Keys read by MAIN.  PD0-PD6 are pulled up (PDPCR = 0x7F) and a pressed key reads 0; exactly one may
# be down.  The number is the key code the scanner at 0x109C6 produces; which legend each has is not
# known from this firmware alone (the radio has seven front keys: F MENU, BACK, DISP, BAND, V/M, A/B,
# GM/X).
KEY_CODES = {"PD0": 0x12, "PD1": 0x1A, "PD2": 0x0E, "PD3": 0x0A, "PD4": 0x0D, "PD5": 0x11, "PD6": 0x0C}
# Other switch inputs, each with its own debounce state machine (addresses in the README).
SWITCHES = {"PF4": ("F", 4), "PF5": ("F", 5), "PF7": ("F", 7), "P20": ("2", 0), "P36": ("3", 6)}
# Rotary encoders: phase A interrupts on every edge, phase B is read in the handler.
ENCODERS = {"dial": (7, ("F", 3)), "knob2": (10, ("F", 1))}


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

    # ---- inputs -------------------------------------------------------
    def key(self, name, down):
        """Press or release a key: "POWER", one of KEY_CODES ("PD0".."PD6") or of SWITCHES."""
        if name == "POWER":
            self.m.power_key(down)
        elif name in KEY_CODES:
            self.m.set_pin("D", int(name[2]), not down)
        else:
            port, bit = SWITCHES[name]
            self.m.set_pin(port, bit, not down)        # taken to be pulled up, closing to ground

    def turn(self, name, steps, gap=0.03):
        """Turn an encoder by `steps` edges of phase A.  The handlers (0x2A18 for IRQ7, 0x2AAE for
        IRQ10) flip the edge they wait for each time and read phase B: a rising edge with B high, or
        a falling edge with B low, gives code 0x80, the opposite 0x81.  Positive steps produce 0x80;
        which way round the knob that is, is not known."""
        irq, (port, bit) = ENCODERS[name]
        m = self.m
        for _ in range(abs(steps)):
            a = m.irq_pins >> irq & 1
            m.set_pin(port, bit, (not a) if steps > 0 else a)
            m.irq_pin(irq, not a)
            m.run(gap)                                 # the handler ignores edges for 4 ticks (20 ms)
