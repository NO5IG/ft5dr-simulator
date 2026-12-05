"""FT5DR MAIN CPU (Renesas H8SX/1668R-class) machine: CPU core + on-chip peripherals.

See ../README.md for what is known about the chip and the board, and what is inferred.
"""
import collections
import ctypes
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "h8sx"))
from h8sx import H8SX, PC, CCR, EXR, SP          # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIRMWARE = os.path.join(HERE, "..", "..", "ft5dr-firmware", "firmware", "FT5D_MAIN_v1.21.bin")

PCLK = 16_000_000          # peripheral clock: the COM-port BRR table at 0x470B6 (0x67 0x33 0x19 0x0C for
                           # 4800/9600/19200/38400) only fits 16 MHz.  SCKCR = 0x0111 makes the system
                           # clock the same, so the crystal is presumably 8 MHz (x2).
IPS = 8_000_000            # virtual instructions per second (taking 2 clock states per instruction)
NVRAM_SIZE = 0x20000       # 1 Mbit I2C EEPROM
SLEEP_OP = b"\x01\x80"
INF = float("inf")

# ---- on-chip register addresses (H8SX/1668R) ---------------------------------
INTCR, IER, ISR = 0xFFFF32, 0xFFFF34, 0xFFFF36
ISCRH, ISCRL, IPRA = 0xFFFD68, 0xFFFD6A, 0xFFFD40
TSTR = 0xFFFFBC
WDT_TCSR, WDT_TCNT = 0xFFFFA4, 0xFFFFA5
ADDRA, ADCSR, ADCR = 0xFFFF90, 0xFFFFA0, 0xFFFFA1
MSTPCRA, MSTPCRB, MSTPCRC = 0xFFFDC8, 0xFFFDCA, 0xFFFDCC
DMAC_BASE, DMRSR = 0xFFFC00, 0xFFFD20

# port name -> (PORT pin-read register, DR output latch, DDR)
PORTS = {}
for _i, _n in enumerate("123456789ABCDEF"):
    if _n in "12356ABCDEF":
        PORTS[_n] = (0xFFFF40 + _i, 0xFFFF50 + _i, 0xFFFB80 + _i)
PORTS["H"] = (0xFFFBA0, 0xFFFBA4, 0xFFFBA8)
PORTS["I"] = (0xFFFBA1, 0xFFFBA5, 0xFFFBA9)
PORTS["J"] = (0xFFFBA2, 0xFFFBA6, 0xFFFBAA)
PORTS["K"] = (0xFFFBA3, 0xFFFBA7, 0xFFFBAB)
PORTS["M"] = (0xFFEE52, 0xFFEE51, 0xFFEE50)
# Port 5 is input only (it shares its pins with the analog inputs AN0-AN7).

# TPU channel -> (base address, TGIA vector, prescaler by TCR.TPSC; None = external clock)
TPU = {
    0: (0xFFFFC0, 88, (1, 4, 16, 64, None, None, None, None)),
    1: (0xFFFFD0, 93, (1, 4, 16, 64, None, None, 256, None)),
    2: (0xFFFFE0, 97, (1, 4, 16, 64, None, None, None, 1024)),
    3: (0xFFFFF0, 101, (1, 4, 16, 64, None, 1024, 256, 4096)),
    4: (0xFFFEE0, 106, (1, 4, 16, 64, None, None, 1024, None)),
    5: (0xFFFEF0, 110, (1, 4, 16, 64, None, None, 256, None)),
}
TPU_TCNT = {base + 6: ch for ch, (base, _, _) in TPU.items()}


def _reg_names():
    n = {INTCR: "INTCR", IER: "IER", IER + 1: "IER", ISR: "ISR", ISR + 1: "ISR", ISCRH: "ISCRH", ISCRL: "ISCRL",
         TSTR: "TSTR", 0xFFFFBD: "TSYR", 0xFFFF68: "DADR0", 0xFFFF69: "DADR1", 0xFFFF6A: "DACR01",
         WDT_TCSR: "WDT.TCSR", WDT_TCNT: "WDT.TCNT", ADCSR: "ADCSR", ADCR: "ADCR",
         0xFFFDC0: "MDCR", 0xFFFDC2: "SYSCR", 0xFFFDC4: "SCKCR", 0xFFFDC6: "SBYCR", MSTPCRA: "MSTPCRA",
         MSTPCRB: "MSTPCRB", MSTPCRC: "MSTPCRC", 0xFFFBCE: "SSIER", 0xFFFE70: "?FFFE70"}
    for ch, base in ((0, 0xFFFF80), (1, 0xFFFF88), (2, 0xFFFF60), (3, 0xFFFE88), (4, 0xFFFE90),
                     (5, 0xFFF600), (6, 0xFFF610)):
        for i, r in enumerate(("SMR", "BRR", "SCR", "TDR", "SSR", "RDR", "SCMR", None, "SEMR")):
            if r and (i < 7 or ch >= 5):
                n[base + i] = f"SCI{ch}.{r}"
    for i in range(8):
        n[ADDRA + 2 * i] = "ADDR" + "ABCDEFGH"[i]
    for i in range(12):
        n[IPRA + 2 * i] = "IPR" + "ABCDEFGHIJKL"[i]
    for i in range(4):
        n[0xFFFD60 + 2 * i] = "IPR" + "QRST"[i]
    for name, (port, dr, ddr) in PORTS.items():
        n[port], n[dr], n[ddr] = "PORT" + name, f"P{name}DR", f"P{name}DDR"
        if name != "M":
            n[ddr + 0x10 if ddr < 0xFFFBA0 else ddr + 4] = f"P{name}ICR"
    n[0xFFEE53] = "PMICR"
    for a, nm in ((0xFFFBB4, "PDPCR"), (0xFFFBB5, "PEPCR"), (0xFFFBB6, "PFPCR"), (0xFFFBB8, "PHPCR"),
                  (0xFFFBB9, "PIPCR"), (0xFFFBBC, "P2ODR"), (0xFFFBBD, "PFODR")):
        n[a] = nm
    for i in (0, 1, 2, 4, 6, 7, 9, 10, 11, 12, 13):
        n[0xFFFBC0 + i] = f"PFCR{i:X}"
    for ch, (base, _, _) in TPU.items():
        regs = ("TCR", "TMDR", "TIORH", "TIORL", "TIER", "TSR", "TCNT", None, "TGRA", None, "TGRB", None,
                "TGRC", None, "TGRD") if ch in (0, 3) else \
               ("TCR", "TMDR", "TIOR", None, "TIER", "TSR", "TCNT", None, "TGRA", None, "TGRB")
        for i, r in enumerate(regs):
            if r:
                n[base + i] = f"TPU{ch}.{r}"
    for base, a, b in ((0xFFFFB0, 0, 1), (0xFFFEC0, 2, 3)):
        for i, r in enumerate(("TCR", "TCSR", "TCORA", "TCORB", "TCNT", "TCCR")):
            n[base + 2 * i], n[base + 2 * i + 1] = f"TMR{a}.{r}", f"TMR{b}.{r}"
    for ch in range(4):
        for off, r in ((0, "DSAR"), (4, "DDAR"), (8, "DOFR"), (0xC, "DTCR"), (0x10, "DBSR"), (0x14, "DMDR"),
                       (0x18, "DACR")):
            n[DMAC_BASE + 0x20 * ch + off] = f"DMAC{ch}.{r}"
        n[DMRSR + ch] = f"DMRSR{ch}"
    for a in range(0xFFEE00, 0xFFEE50):
        n[a] = f"USB+{a - 0xFFEE00:02X}"
    return n


REG_NAMES = _reg_names()


class SCI:
    """H8SX SCI channel.  Registers: SMR BRR SCR TDR SSR RDR SCMR (+0..+6); SCI5/6 also SEMR (+8).

    Hooks for a co-simulation:
        on_tx = callable(byte)   called when the byte's stop bit has gone out
        feed(bytes)              queue bytes for the receiver; each arrives one byte time after the last
    """
    TDRE, RDRF, ORER, FER, PER, TEND = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04

    def __init__(self, m, n, base, eri, rxi, txi, tei):
        self.m, self.n, self.name, self.base = m, n, f"sci{n}", base
        self.eri, self.rxi, self.txi, self.tei = eri, rxi, txi, tei
        self.r = bytearray(16)
        self.ssr = self.TDRE | self.TEND
        self.rx = collections.deque()
        self.on_tx = None
        self.tx_log = bytearray()
        self.tx_ready_at = 0.0
        self.rx_ready_at = 0.0
        self.tx_wire = collections.deque()      # (time the byte is complete on the wire, byte)
        self.overruns = 0

    def reset(self):
        """Registers as after a chip reset; bytes in flight are lost.  Hooks and logs stay."""
        self.r = bytearray(16)
        self.ssr = self.TDRE | self.TEND
        self.rx.clear()
        self.tx_wire.clear()
        self.tx_ready_at = self.rx_ready_at = 0.0

    def baud(self):
        if self.r[0] & 0x80:                    # clocked synchronous
            return PCLK / (4 * (4 ** (self.r[0] & 3)) * (self.r[1] + 1))
        div = 32
        if self.n >= 5 and self.r[8] & 0x08:    # SEMR.ABCS: 8 base clocks per bit
            div = 16
        return PCLK / (div * (4 ** (self.r[0] & 3)) * (self.r[1] + 1))

    def byte_time(self):
        if self.r[0] & 0x80:
            return 8.0 / self.baud()
        bits = 1 + (7 if self.r[0] & 0x40 else 8) + (1 if self.r[0] & 0x20 else 0) + (2 if self.r[0] & 0x08 else 1)
        return bits / max(self.baud(), 50.0)

    def feed(self, data):
        if isinstance(data, int):
            data = (data,)
        self.rx.extend(data)
        self.m._dirty = True

    def deadline(self):
        """Earliest time tick() can do anything unless the firmware touches a
        register or feed() is called first."""
        t = self.tx_wire[0][0] if self.tx_wire else INF
        if not self.ssr & self.TDRE and self.tx_ready_at < t:
            t = self.tx_ready_at
        if self.rx and not self.ssr & self.RDRF and self.r[2] & 0x10 and self.rx_ready_at < t:
            t = self.rx_ready_at
        return t

    def read(self, reg):
        if reg == 4:
            return self.ssr
        return self.r[reg]

    def write(self, reg, v):
        if reg == 3:                                   # TDR
            self.load_tdr(v)
        elif reg == 4:                                 # flags clear by writing 0 (TEND is read-only)
            self.ssr &= v | self.TEND
        else:
            self.r[reg] = v

    def load_tdr(self, v):
        self.r[3] = v
        self.ssr &= ~(self.TDRE | self.TEND)
        # Bytes follow one another at exactly the baud rate.  The firmware
        # only notices the transmitter is free at the next device tick, so
        # time each byte from when the previous one ideally finished (never
        # banking more than two byte times) rather than from now.
        now, bt = self.m.now, self.byte_time()
        self.tx_ready_at = max(self.tx_ready_at, now - 2 * bt) + bt
        if self.r[2] & 0x20:
            self.tx_log.append(v)
            # the far end has the byte when its stop bit is over, not now
            self.tx_wire.append((self.tx_ready_at, v))

    def tick(self, now):
        scr = self.r[2]
        while self.tx_wire and now >= self.tx_wire[0][0]:
            v = self.tx_wire.popleft()[1]
            if self.on_tx:
                self.on_tx(v)
        if not self.ssr & self.TDRE and now >= self.tx_ready_at:
            self.ssr |= self.TDRE | self.TEND
        if self.rx and not self.ssr & self.RDRF and scr & 0x10 and now >= self.rx_ready_at:
            self.r[5] = self.rx.popleft()
            self.ssr |= self.RDRF
            self.rx_ready_at = now + self.byte_time()
        m = self.m
        if self.ssr & self.RDRF and scr & 0x40 and m.dmac.request(self.rxi):
            self.ssr &= ~self.RDRF                     # the DMAC took the byte
        if self.ssr & self.TDRE and scr & 0x80 and scr & 0x20:
            m.dmac.request(self.txi)                   # the DMAC loads TDR, which clears TDRE
        irq = m.irq
        irq.level(self.rxi, bool(self.ssr & self.RDRF and scr & 0x40))
        irq.level(self.eri, bool(self.ssr & (self.ORER | self.FER | self.PER) and scr & 0x40))
        irq.level(self.txi, bool(self.ssr & self.TDRE and scr & 0x80 and scr & 0x20))
        irq.level(self.tei, bool(self.ssr & self.TEND and scr & 0x04 and scr & 0x20))


class DMAC:
    """The four DMAC channels, as far as the firmware uses them: byte transfers
    started by an on-chip peripheral's interrupt request (DMRSR holds the
    vector number of the request, e.g. an SCI's RXI or TXI)."""

    def __init__(self, m):
        self.m = m
        self.transfers = [0, 0, 0, 0]

    def _l(self, a):
        io = self.m.io
        return (io[a] << 24) | (io[a + 1] << 16) | (io[a + 2] << 8) | io[a + 3]

    def _setl(self, a, v):
        io = self.m.io
        for i in range(4):
            io[a + i] = (v >> (24 - 8 * i)) & 0xFF

    def request(self, vec):
        """A peripheral raises interrupt `vec`.  If an enabled DMAC channel is
        set up for it, do one transfer and return True (the request is cleared
        by the transfer and does not reach the CPU)."""
        m = self.m
        io = m.io
        for ch in range(4):
            if io[DMRSR + ch] != vec:
                continue
            base = DMAC_BASE + 0x20 * ch
            dmdr = self._l(base + 0x14)
            if not dmdr & 0x80000000:                  # DTE
                continue
            if (dmdr >> 6) & 3 != 2:                   # DTF: 2 = on-chip module interrupt
                continue
            dacr = self._l(base + 0x18)
            size = 1 << ((dmdr >> 14) & 3)             # DTSZ: 0 byte, 1 word, 2 long
            src, dst, cnt = self._l(base), self._l(base + 4), self._l(base + 0xC)
            v = 0
            for i in range(size):
                v = (v << 8) | m.bus_read(src + i)
            for i in range(size):
                m.bus_write(dst + i, (v >> (8 * (size - 1 - i))) & 0xFF)
            sat, dat = (dacr >> 20) & 3, (dacr >> 16) & 3      # 0 fixed, 2 increment, 3 decrement
            if sat == 2:
                src += size
            elif sat == 3:
                src -= size
            if dat == 2:
                dst += size
            elif dat == 3:
                dst -= size
            self._setl(base, src & 0xFFFFFFFF)
            self._setl(base + 4, dst & 0xFFFFFFFF)
            self.transfers[ch] += 1
            if cnt:                                    # DTCR = 0 means free running
                cnt = max(cnt - size, 0)
                self._setl(base + 0xC, cnt)
                if cnt == 0:
                    dmdr &= ~0x80000000                # DTE cleared at the end
                    dmdr |= 0x00010000                 # DTIF
                    self._setl(base + 0x14, dmdr)
                    if dmdr & 0x00000100:              # DTIE
                        m.irq.pulse(128 + ch)
            return True
        return False


class IRQC:
    def __init__(self, m):
        self.m = m
        self.pending = set()

    def level(self, vec, on):
        if on:
            self.pending.add(vec)
        else:
            self.pending.discard(vec)

    def pulse(self, vec):
        self.pending.add(vec)

    def best(self):
        """Interrupt control mode 0 (INTCR = 0, which is what the firmware
        selects): only CCR.I masks, and the lowest vector number wins."""
        return (min(self.pending), -1) if self.pending else (None, -1)


class _MemView:
    """dict-like byte access to the on-chip register area backed by CPU memory."""
    def __init__(self, mem):
        self.mem = mem

    def get(self, a, default=0):
        return self.mem[a]

    def __getitem__(self, a):
        return self.mem[a]

    def __setitem__(self, a, v):
        self.mem[a] = v & 0xFF


class Machine:
    """The MAIN CPU and its on-chip peripherals.

    Hooks for a co-simulation and for stand-in models of external chips:
        sci[n].on_tx / sci[n].feed()     serial channels (n = 0..6)
        pins[name]                       levels on a port's input pins (name in PORTS), default 0xFF
        on_port(name, cb)                cb(old, new) when the firmware changes that port's output latch
        analog[ch]                       A/D inputs AN0..AN7, 16-bit left-aligned
        irq_pin(n, level)                external IRQn pins
        nvram                            the 128 KiB I2C EEPROM's contents
    """

    def __init__(self, image=None, trace=False, nvram=None):
        """image: firmware bytes (default: FT5D_MAIN_v1.21.bin).  nvram: a file to load the
        EEPROM from and save it to, or its contents as bytes (b"" = blank)."""
        if image is None:
            image = open(FIRMWARE, "rb").read()
        self.read_hooks = {}               # addr -> callable() -> byte
        self.write_hooks = {}              # addr -> callable(old, new)
        self.trace = trace
        self._seen = set()
        self.read_counts = collections.Counter()
        self.write_counts = collections.Counter()
        self.insns = 0
        self.sleeping = False
        self.held = False                  # reset pin asserted: the firmware does not run
        self.stopped = None
        self.cpu = H8SX(self._io_read, self._io_write)
        self.cpu.load(0, image)
        if trace:
            self.cpu.hook(0xFFEA00, 0x1000000)
        self.cpu.reset()
        self.io = _MemView(self.cpu.mem)
        self.irq = IRQC(self)
        self.dmac = DMAC(self)
        self.sci = {
            0: SCI(self, 0, 0xFFFF80, 144, 145, 146, 147), 1: SCI(self, 1, 0xFFFF88, 148, 149, 150, 151),
            2: SCI(self, 2, 0xFFFF60, 152, 153, 154, 155), 3: SCI(self, 3, 0xFFFE88, 156, 157, 158, 159),
            4: SCI(self, 4, 0xFFFE90, 160, 161, 162, 163), 5: SCI(self, 5, 0xFFF600, 222, 220, 221, 223),
            6: SCI(self, 6, 0xFFF610, 226, 224, 225, 227),
        }
        self._sci_at = {}
        for s in self.sci.values():
            for reg in range(7 if s.n < 5 else 9):
                self._sci_at[s.base + reg] = (s, reg)
        for a in self._sci_at:
            self.cpu.hook(a)
        self.cpu.hook(ISR, ISR + 2)
        self.cpu.hook(WDT_TCSR, WDT_TCSR + 2)
        for a in TPU_TCNT:
            self.cpu.hook(a, a + 2)
        # Ports: pin reads go through _rb so that input pins show `pins`.
        self.pins = {name: 0xFF for name in PORTS}
        # PF6: POWER switch, high while pressed.  PF2: version strap, read once at the first start
        # (0xE924, stored in FF8011 / EEPROM 0x23): low = normal transmit limits (table 0xFB10),
        # high = 140-174 / 420-470 MHz transmit (table 0x100D4).  Taken to be fitted (low) on a
        # stock radio.  PF7: PTT, high while pressed (the scanner at 0x1068E waits for low, then
        # reports key 0x17 when the pin goes high and 0x18 when it returns low).
        self.pins["F"] = 0x3B
        self._port_at = {port: name for name, (port, dr, ddr) in PORTS.items()}
        self._dr_at = {dr: name for name, (port, dr, ddr) in PORTS.items()}
        for name, (port, dr, ddr) in PORTS.items():
            if name != "H":
                self.cpu.hook(port)
        self.port_hooks = {}
        # Built into the CPU core (see h8sx/api.inc): the A/D converter and port H with its I2C EEPROM.
        self.cpu.hook(ADCSR, on=2)
        for a in PORTS["H"]:
            self.cpu.hook(a, on=2)
        self._ph_old = ctypes.c_ubyte.in_dll(self.cpu.lib, "h8_ph_old")
        self.analog = self.cpu.analog()
        for i in range(8):
            self.analog[i] = 0x8000
        self.set_battery(8.0)
        self.nvram = self.cpu.i2cmem()
        ctypes.memset(self.nvram, 0xFF, NVRAM_SIZE)
        # `nvram` is a file to load (and save to), or the contents themselves as
        # bytes; empty bytes give a blank EEPROM.
        if isinstance(nvram, (bytes, bytearray)):
            self.nvram_path = None
            ctypes.memmove(self.nvram, bytes(nvram[:NVRAM_SIZE]), min(len(nvram), NVRAM_SIZE))
        else:
            self.nvram_path = nvram
            if nvram and os.path.exists(nvram):
                data = open(nvram, "rb").read()[:NVRAM_SIZE]
                ctypes.memmove(self.nvram, data, len(data))
        self.timers = {}                   # name -> next fire time
        self.tpu_sync = {}                 # channel -> time TCNT in memory was last brought up to date
        self.wdt_kick = False
        self.wdt_overflows = 0
        self.wdt_resets = False            # set True to let a watchdog overflow reset the CPU
        self.irq_counts = collections.Counter()    # vector -> interrupts taken
        self.irq_pins = 0xFFFF             # IRQn pin levels (idle high)
        # Registers _tick_devices reads that the firmware writes without a
        # callback: step() skips the tick while they, and everything else it
        # depends on, are unchanged and no deadline has passed.
        watch = [TSTR, IER, IER + 1, WDT_TCSR, WDT_TCNT]
        for ch, (base, _, _) in TPU.items():
            watch += [base, base + 4, base + 8, base + 9]
        for a in watch:
            self.cpu.watch(a)
        self._dirty = True                 # something outside the CPU changed a device's state
        self._due = 0.0                    # earliest time a device has something to do by itself

    @property
    def now(self):
        return self.insns / IPS

    # ---- hooks --------------------------------------------------------
    def on_port(self, name, cb):
        """Call cb(old, new) whenever the firmware writes port `name`'s output latch."""
        dr = PORTS[name][1]
        self.port_hooks[name] = cb
        self.write_hooks[dr] = cb
        if name == "H":
            self.cpu.lib.h8_ph_set_pass(0xFC)          # PH0/PH1 are the I2C bus, handled in the core
        else:
            self.cpu.hook(dr)

    def set_pin(self, name, bit, level):
        """Drive one input pin of a port."""
        v = self.pins[name]
        v = (v | (1 << bit)) if level else (v & ~(1 << bit))
        self.pins[name] = v
        if name == "H":
            self.cpu.lib.h8_ph_set_ext(v)

    def port_out(self, name):
        """The port's output latch and direction register."""
        port, dr, ddr = PORTS[name]
        return self.io[dr], self.io[ddr]

    # ---- I/O ----------------------------------------------------------
    def bus_read(self, a):
        """Byte read as a DMAC transfer sees it."""
        a &= 0xFFFFFF
        return self._rb(a) if a >= 0xFFEA00 else self.io[a]

    def bus_write(self, a, b):
        a &= 0xFFFFFF
        if a >= 0xFFEA00:
            self._wb(a, b)
        else:
            self.io[a] = b

    def _rb(self, a):
        hit = self._sci_at.get(a)
        if hit:
            return hit[0].read(hit[1])
        h = self.read_hooks.get(a)
        if h:
            return h()
        name = self._port_at.get(a)
        if name:
            if name == "H":
                return self.cpu.dev_read(a)
            # PORTn: output latch on output pins, external level on inputs
            port, dr, ddr = PORTS[name]
            d = self.io[ddr]
            return (self.io[dr] & d) | (self.pins[name] & ~d & 0xFF)
        if a == ADCSR:
            return self.cpu.dev_read(a)
        ch = TPU_TCNT.get(a & ~1)
        if ch is not None:
            self._tpu_advance(ch, self.now)
        return self.io[a]

    def _io_read(self, addr, size):
        v = 0
        for i in range(size):
            v = (v << 8) | self._rb(addr + i)
        self.read_counts[addr] += 1
        if self.trace and ('R', addr) not in self._seen:
            self._seen.add(('R', addr))
            print(f"[main-io] R{size} {addr:06x} {REG_NAMES.get(addr, ''):<11} -> {v:x} pc={self.cpu.pc:06x}",
                  file=sys.stderr)
        return v

    def _wb(self, a, b):
        hit = self._sci_at.get(a)
        wh = self.write_hooks.get(a)
        if a in (0xFFFBA4, 0xFFFBA8):                  # PHDR / PHDDR: I2C bus in the core
            if wh and self.io[a] == b:
                # The core has stored the byte already and is telling us that
                # one of the bits it does not handle itself has changed.
                old = self._ph_old.value
                if old != b:
                    wh(old, b)
            else:
                self.cpu.dev_write(a, b)               # a wider access; the core calls back if need be
        elif wh:
            old = self.io[a]
            self.io[a] = b
            wh(old, b)
        elif hit:
            hit[0].write(hit[1], b)
            self._dirty = True                         # (reading an SCI register changes nothing)
        elif a in (ISR, ISR + 1):                      # ISR: write 0 clears
            self.io[a] = self.io[a] & b
            self._dirty = True
        elif a in TPU_TCNT or (a - 1) in TPU_TCNT:
            self.io[a] = b
            self.tpu_sync[TPU_TCNT[a & ~1]] = self.now
            self._dirty = True
        else:
            self.io[a] = b

    def _io_write(self, addr, size, val):
        if self.trace and ('W', addr) not in self._seen:
            self._seen.add(('W', addr))
            print(f"[main-io] W{size} {addr:06x} {REG_NAMES.get(addr, ''):<11} <- {val:x} pc={self.cpu.pc:06x}",
                  file=sys.stderr)
        self.write_counts[addr] += 1
        if addr == WDT_TCSR and size == 2:             # WDT: password in the high byte
            self._dirty = True
            if (val >> 8) == 0xA5:
                self.io[WDT_TCSR] = val & 0xFF
            elif (val >> 8) == 0x5A:                   # load TCNT -> restarts the count
                self.io[WDT_TCNT] = val & 0xFF
                self.wdt_kick = True
            return
        for i in range(size):
            self._wb(addr + i, (val >> (8 * (size - 1 - i))) & 0xFF)

    # ---- timers -------------------------------------------------------
    def _tpu_rate(self, ch):
        """Counts per second of a running TPU channel on an internal clock, else None."""
        base, vec, presc = TPU[ch]
        if not self.io[TSTR] >> ch & 1:
            return None
        div = presc[self.io[base] & 7]
        return PCLK / div if div else None

    def _tpu_advance(self, ch, now):
        """Bring TCNT in memory up to date; return the time of the next compare match A."""
        base, vec, presc = TPU[ch]
        rate = self._tpu_rate(ch)
        if rate is None:
            self.tpu_sync.pop(ch, None)
            return INF
        io = self.io
        last = self.tpu_sync.get(ch)
        if last is None:
            last = now
        tcnt = (io[base + 6] << 8) | io[base + 7]
        tgra = (io[base + 8] << 8) | io[base + 9]
        clear_a = (io[base] >> 5) & 7 == 1             # TCR.CCLR: TCNT cleared by compare match A
        period = (tgra + 1) if clear_a else 0x10000
        to_match = (tgra - tcnt) % period + 1           # counts until the match is signalled
        n = int((now - last) * rate + 1e-9)
        if n:
            if n >= to_match:
                io[base + 5] = io[base + 5] | 1          # TSR.TGFA
                if io[base + 4] & 1:                      # TIER.TGIEA
                    self.irq.pulse(vec)
            if clear_a:
                tcnt = (tcnt + n) % period
            else:
                tcnt = (tcnt + n) & 0xFFFF
            io[base + 6], io[base + 7] = tcnt >> 8, tcnt & 0xFF
            last += n / rate
            to_match = (tgra - tcnt) % period + 1
        self.tpu_sync[ch] = last
        return last + to_match / rate

    def _tick_devices(self):
        now = self.now
        for s in self.sci.values():
            s.tick(now)
        for ch in TPU:
            t = self._tpu_advance(ch, now)
            if t is INF:
                self.timers.pop(f"tpu{ch}", None)
            else:
                self.timers[f"tpu{ch}"] = t
        tcsr = self.io[WDT_TCSR]                       # WDT
        if tcsr & 0x20:
            p = 256 * (2, 64, 128, 512, 2048, 8192, 32768, 131072)[tcsr & 7] / PCLK
            t = self.timers.get("wdt")
            if t is None or self.wdt_kick:
                self.wdt_kick = False
                self.timers["wdt"] = now + p * (256 - self.io[WDT_TCNT]) / 256
            elif now >= t:
                self.timers["wdt"] = max(t + p, now)
                if tcsr & 0x40:                        # watchdog mode: overflow resets the chip
                    self.wdt_overflows += 1
                    if self.wdt_resets:
                        self.reset()
                else:                                  # interval timer
                    self.io[WDT_TCSR] = tcsr | 0x80
                    self.irq.pulse(81)
        else:
            self.timers.pop("wdt", None)
        # external IRQ pins: request when flagged and enabled
        ier = (self.io[IER] << 8) | self.io[IER + 1]
        isr = (self.io[ISR] << 8) | self.io[ISR + 1]
        for n in range(16):
            self.irq.level(64 + n, bool(isr >> n & 1 and ier >> n & 1))

    def reset(self):
        """Power-on reset (the battery was out): CPU registers, RAM and the on-chip registers
        are as after construction, the firmware starts from its reset vector.  Kept: the EEPROM,
        the levels on the input pins and analog inputs, every hook, and the clock (`insns`
        goes on counting, so `now` stays in step with whatever else shares the time base)."""
        io = self.io
        old = {name: io[PORTS[name][1]] for name in self.port_hooks}
        ctypes.memset(ctypes.byref(self.cpu.mem, 0xFEE000), 0, 0x1000000 - 0xFEE000)
        self.cpu.lib.h8_dev_reset()
        self.cpu.reset()
        for s in self.sci.values():
            s.reset()
        self.dmac.transfers = [0, 0, 0, 0]
        self.irq.pending.clear()
        self.timers.clear()
        self.tpu_sync.clear()
        self.wdt_kick = False
        self.sleeping = False
        self.stopped = None
        self._dirty = True
        self._due = 0.0
        self.cpu.watch_sync()
        for name, v in old.items():                    # the output latches all went to 0
            if v:
                self.port_hooks[name](v, 0)

    def power_key(self, down):
        """The POWER switch.  Inferred from the firmware: pressing it pulls
        P1.3 / IRQ3 low (the falling edge wakes the CPU from software standby,
        handler 0x24CE) and raises PF6, which the wake-up handler wants to see
        high for 12 polls before it turns the radio on."""
        self.set_pin("1", 3, not down)
        self.set_pin("F", 6, down)
        self.irq_pin(3, not down)

    def set_battery(self, volts):
        """Supply voltage on AN0.  Measured on the mono-band screen, which prints the voltage:
        counts 48, 96, 108, 128, 160, 200 read "Dry 3.3V", "Lit 6.6V", "Lit 7.4V", "Lit 8.8V",
        "Ext 11.0V", "Ext 13.7V", so one count is 0.06875 V (the firmware scales the reading
        with x 0x1AE6 / 65536 at 0x348E before converting it to BCD)."""
        self.analog[0] = min(255, max(0, round(volts / 0.06875))) << 8

    def _irq_sense(self, n):
        """ISCR sense field of IRQn: 0 low level, 1 falling, 2 rising, 3 both edges."""
        base = ISCRL if n < 8 else ISCRH
        w = (self.io[base] << 8) | self.io[base + 1]
        return w >> (2 * (n & 7)) & 3

    def irq_pin(self, n, level):
        """Drive external IRQn pin; an edge of the kind selected in ISCR latches
        the request flag in ISR.  (Low-level sense is treated as falling edge.)"""
        level = int(bool(level))
        old = self.irq_pins >> n & 1
        self.irq_pins = (self.irq_pins & ~(1 << n)) | (level << n)
        sense = self._irq_sense(n)
        fall, rise = old and not level, level and not old
        if (fall and sense != 2) or (rise and sense >= 2):
            a = ISR + 1 if n < 8 else ISR
            self.io[a] = self.io[a] | (1 << (n & 7))
        self._dirty = True

    # ---- run loop -----------------------------------------------------
    def step(self, n=2000):
        cpu = self.cpu
        if self.held:                      # time passes, nothing else does
            self.insns += n
            return
        # Stop at the next device deadline, so that e.g. DMAC-fed serial bytes
        # follow one another at the baud rate and not at the step size.
        if self._due < INF:
            k = int((self._due - self.insns / IPS) * IPS) + 1
            if k < n:
                n = max(k, 16)
        # One request is offered per step.  A request left over from the last offer (another one
        # went first, or interrupts were masked) must not wait for the next device deadline: with
        # two timers running, the one with the lower vector would be served at each of its own
        # deadlines and the other's request would sit until it was overwritten by its next one.
        if self.irq.pending and n > 32:
            n = 32
        if not self.sleeping:
            flags = cpu.step(n)
            if flags & 1:
                reason, sig, _ = cpu.halt_info()
                if bytes(cpu.mem[cpu.pc:cpu.pc + 2]) == SLEEP_OP:
                    self.sleeping = True
                else:
                    self.stopped = f"halt sig={sig} pc={cpu.pc:06x} op={bytes(cpu.mem[cpu.pc:cpu.pc+4]).hex()}"
            elif 0x100000 <= cpu.pc < 0xFF2000:
                # Executing where there is neither flash nor RAM: a crashed program (a broken
                # image).  A real CPU would go on fetching whatever the empty bus returns; the
                # model stops here, since nothing meaningful can follow and the core is very
                # slow outside the flash.
                self.stopped = f"program counter left the memory: pc={cpu.pc:06x}"
        else:
            flags = cpu.step(0)
        self.insns += n
        # The tick and the interrupt offer below do nothing unless a request is
        # pending, a deadline has passed, the firmware wrote to a device
        # (_dirty) or changed another register the tick reads (flags), or
        # something was fed in from outside (_dirty).
        if not (flags or self._dirty or self.irq.pending) and self.insns / IPS < self._due:
            return
        self._dirty = False
        self._tick_devices()
        cpu.watch_sync()
        due = min(self.timers.values(), default=INF)
        for s in self.sci.values():
            t = s.deadline()
            if t < due:
                due = t
        self._due = due
        vec, prio = self.irq.best()
        if vec is not None and not cpu.reg(CCR) & 0x80:
            if self.sleeping:
                cpu.set_reg(PC, cpu.pc + 2)
                self.sleeping = False
            if cpu.interrupt(vec, prio=prio):
                self.irq_counts[vec] += 1
                if 64 <= vec < 80:
                    if self._irq_sense(vec - 64):
                        # edge-sensed IRQn: the flag clears itself when the interrupt is accepted
                        n = vec - 64
                        a = ISR + 1 if n < 8 else ISR
                        self.io[a] = self.io[a] & ~(1 << (n & 7))
                        self.irq.pending.discard(vec)
                elif not (144 <= vec < 164 or 220 <= vec < 228):
                    self.irq.pending.discard(vec)      # SCI requests are levels; the rest are one-shot

    def save_nvram(self):
        if self.nvram_path:
            open(self.nvram_path, "wb").write(bytes(self.nvram))

    def run(self, seconds):
        end = self.now + seconds
        while self.now < end and not self.stopped:
            self.step()
        if self.cpu.lib.h8_i2cmem_take_dirty():
            self.save_nvram()
        return self.stopped
