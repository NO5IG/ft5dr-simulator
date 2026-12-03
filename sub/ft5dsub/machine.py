"""Yaesu FT5DR SUB CPU (Renesas RX64M-class, firmware FT5D_SUB): CPU core + on-chip peripherals.

See ../README.md for what is modelled and the evidence for each part."""
import collections
import heapq
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "rx"))
from rx import RX, PC, PSW           # noqa: E402
sys.path.insert(0, os.path.join(HERE, ".."))
import numpy as np                   # noqa: E402
from ft5dsub.lcd import LCD          # noqa: E402
from ft5dsub.sdhi import SDHI, SDCard  # noqa: E402

FIRMWARE = os.path.join(HERE, "..", "..", "ft5dr-firmware", "firmware", "FT5D_SUB_v1.10.bin")
FLASH_BASE = 0xFFC00000

# Clocks, from the firmware's own set-up (README "clocks"): 12 MHz crystal x16 = 192 MHz PLL,
# ICLK = PCLKA = PCLKB = 48 MHz.  IPS is the instructions executed per virtual second.
PCLK = 48_000_000
IPS = 24_000_000

OSCOVFSR = 0x8003C
IR, IER, IPR, DMRSR = 0x87000, 0x87200, 0x87300, 0x87400
SLIBXR, SLIAR = 0x87700, 0x87900          # software-configurable interrupt source tables, indexed by vector
GRPBL0, GRPBL1, GENBL0, GENBL1 = 0x87630, 0x87634, 0x87670, 0x87674
VEC_GROUPBL0, VEC_GROUPBL1 = 110, 111
DMAC, DMAST = 0x82000, 0x82200
EXDMAC0 = 0x82800
EXDMAC_WORD_TIME = 125e-9      # assumed: 6 bus clocks at 48 MHz for a read + write of one pixel
CORE_STEPPED, CORE_WAIT = 1, 4

# 16-bit timers with compare match A: (name, start reg, start bit, base, TIER off, TGRA off, table, source)
TIMERS = (
    ("tpu0", 0x88100, 0, 0x88110, 4, 8, SLIBXR, 15),
    ("tpu1", 0x88100, 1, 0x88120, 4, 8, SLIBXR, 20),
    ("tpu2", 0x88100, 2, 0x88130, 4, 8, SLIBXR, 24),
    ("tpu3", 0x88100, 3, 0x88140, 4, 8, SLIBXR, 28),
    ("tpu4", 0x88100, 4, 0x88150, 4, 8, SLIBXR, 33),
    ("tpu5", 0x88100, 5, 0x88160, 4, 8, SLIBXR, 37),
    ("mtu0", 0xC1280, 0, 0xC1300, 4, 8, SLIAR, 1),
    ("mtu1", 0xC1280, 1, 0xC1380, 4, 8, SLIAR, 8),
    ("mtu2", 0xC1280, 2, 0xC1400, 4, 8, SLIAR, 12),
    ("mtu6", 0xC1A80, 6, 0xC1A00, 8, 0x18, SLIAR, 30),
)
PRESCALE = (1, 4, 16, 64)
# compare-match timers: (name, start reg, bit, base(CMCR), vector or None, PERIB source)
CMTS = (
    ("cmt0", 0x88000, 0, 0x88002, 28, None),
    ("cmt1", 0x88000, 1, 0x88008, 29, None),
    ("cmt2", 0x88010, 0, 0x88012, None, 1),
    ("cmt3", 0x88010, 1, 0x88018, None, 2),
)
_TPU_TSR = frozenset(0x88115 + 0x10 * n for n in range(6))
_TCNT_OF = {0x88116 + 0x10 * n: 0x88110 + 0x10 * n for n in range(6)}
_TCNT_OF.update({0xC1A10: 0xC1A00, 0x88004: 0x88002, 0x8800A: 0x88008, 0x88014: 0x88012, 0x8801A: 0x88018})
# SCI channel -> (base, RXI vector); TXI = RXI + 1; TEI/ERI are GROUPBL0 bits 2n / 2n+1
SCI_CH = {0: (0x8A000, 58), 1: (0x8A020, 60), 2: (0x8A040, 62), 3: (0x8A060, 80), 4: (0x8A080, 82),
          5: (0x8A0A0, 84), 6: (0x8A0C0, 86), 7: (0x8A0E0, 98), 12: (0x8B300, 116)}


class SCI:
    """RX SCIg channel: SMR BRR SCR TDR SSR RDR SCMR SEMR at base+0..7.  Asynchronous mode only."""

    def __init__(self, m, n, base, vec_rxi):
        self.m, self.n, self.base, self.vec = m, n, base, vec_rxi
        self.grp_bit = 2 * n if n < 8 else 16
        self.rxq = collections.deque()
        self.rdr = 0
        self.rdrf = False
        self.orer = False
        self.on_tx = None                    # callable(byte)
        self.tx_log = bytearray()
        self.tdre = True
        self.tend = True
        self._rx_sched = False

    def reset(self):
        """As after a chip reset; bytes in flight are lost.  on_tx and the log stay."""
        self.rxq.clear()
        self.rdr = 0
        self.rdrf = self.orer = False
        self.tdre = self.tend = True
        self._rx_sched = False

    def baud(self):
        io = self.m.io
        n = io.get(self.base, 0) & 3
        semr = io.get(self.base + 7, 0)
        div = 64 * (2 ** (2 * n - 1)) if n else 32
        if semr & 0x10:                      # ABCS: 8 base clock cycles per bit
            div //= 2
        if semr & 0x40:                      # BGDM: double speed generator
            div //= 2
        return PCLK / (div * (io.get(self.base + 1, 0xFF) + 1))

    def rx(self, data):
        """Inject received bytes (an int or a bytes-like); they arrive at the programmed baud rate."""
        if isinstance(data, int):
            data = (data,)
        self.rxq.extend(data)
        self._sched_rx()

    feed = rx

    def _sched_rx(self):
        if self.rxq and not self._rx_sched:
            self._rx_sched = True
            self.m.after(10.0 / self.baud(), self._rx_byte)

    def _rx_byte(self):
        self._rx_sched = False
        scr = self.m.io.get(self.base + 2, 0)
        if not self.rxq:
            return
        if not scr & 0x10:                   # receiver off: the byte is lost on the wire
            self.rxq.popleft()
        elif self.rdrf:
            self.rxq.popleft()
            self.orer = True
            self.m.update_groups()
        else:
            self.rdr = self.rxq.popleft()
            self.rdrf = True
            if scr & 0x40:
                self.m.raise_irq(self.vec)
        self._sched_rx()

    def read(self, reg):
        if reg == 4:
            return ((0x80 if self.tdre else 0) | (0x40 if self.rdrf else 0) | (0x20 if self.orer else 0)
                    | (0x04 if self.tend else 0))
        if reg == 5:
            self.rdrf = False
            return self.rdr
        return self.m.io.get(self.base + reg, 0)

    def write(self, reg, v):
        io = self.m.io
        if reg == 3:
            self.tx_log.append(v)
            self.tdre = False
            self.tend = False
            self.m.after(10.0 / self.baud(), self._tx_done, v)
            self.m.update_groups()
            return
        if reg == 4:
            if not v & 0x20 and self.orer:
                self.orer = False
                self.m.update_groups()
            return
        old = io.get(self.base + reg, 0)
        io[self.base + reg] = v
        if reg == 2:
            if v & 0x80 and v & 0x20 and not (old & 0x80 and old & 0x20) and self.tdre:
                self.m.raise_irq(self.vec + 1)          # TXI when TIE/TE come on with an empty TDR
            self.m.update_groups()

    def _tx_done(self, v):
        if self.on_tx:
            self.on_tx(v)
        self.tdre = True
        self.tend = True
        if self.m.io.get(self.base + 2, 0) & 0x80:
            self.m.raise_irq(self.vec + 1)
        self.m.update_groups()

    def group_bits(self):
        scr = self.m.io.get(self.base + 2, 0)
        v = 0
        if self.tend and scr & 0x04 and scr & 0x20:
            v |= 1 << self.grp_bit
        if self.orer and scr & 0x40:
            v |= 2 << self.grp_bit
        return v


class Machine:
    def __init__(self, firmware=FIRMWARE, trace=False):
        self.io = {}
        self.trace = trace
        self._seen = set()
        self.read_counts = collections.Counter()
        self.insns = 0
        self.stopped = None
        self.waiting = False
        self.held = False                        # reset pin asserted / no supply: time passes, nothing runs
        self.irq_counts = collections.Counter()
        self._pending = set()
        self._vectors = {}                       # (table, source) -> vector
        self._events = []                        # heap of (insn time, seq, fn, args)
        self._seq = 0
        self.dma_counts = collections.Counter()
        self.cpu = RX(self._io_read, self._io_write)
        with open(firmware, "rb") as f:
            self.cpu.load(FLASH_BASE, f.read())
        self.cpu.hook(0x80000, 0x100000)
        self.cpu.hook_ext(0x06000000, 0x07000000)
        self._mirrored = set()
        for a in _TPU_TSR:                       # polled in the firmware's delay loops
            self._mirror(a, a + 1)
        self._mirror(0x89000, 0x89002)           # ADCSR of both A/D units: polled for end of scan
        self._mirror(0x89100, 0x89102)
        self._mirror(0x8AC38, 0x8AC3C)           # SDHI SDSTS1: polled for card detect by the main loop
        self.cpu.reset()
        self.lcd = LCD()
        self._exdmac_busy = False
        self.exdmac_log = []
        self.exdmac_count = 0
        self.sci = {n: SCI(self, n, base, vec) for n, (base, vec) in SCI_CH.items()}
        self._sci_at = {}
        for s in self.sci.values():
            for r in range(8):
                self._sci_at[s.base + r] = (s, r)
        self.pin_in = collections.defaultdict(lambda: 0xFF)   # port number -> level seen on input pins
        self.on_port = None                      # callable(port, output latch, direction)
        self.adc_source = self._adc_default      # callable(unit, channel) -> 12-bit sample
        self._touch = None                       # (x, y) while the panel is pressed
        self._timer_state = {}
        self.sdhi = SDHI(self)
        self.sdhi._sync()
        self._adc_busy = [False, False]
        self.adc_scans = [0, 0]

    def reset(self):
        """Power-on reset (the battery was out): the firmware starts from its reset vector with
        the on-chip registers, the internal RAM, the LCD module and the card interface as after
        construction.  Kept: an inserted SD card, the hooks (on_tx, on_port, adc_source, the
        LCD's on_update) and the clock (`insns` goes on counting)."""
        self.io.clear()
        self._pending.clear()
        self._vectors.clear()
        self._events.clear()
        self._timer_state.clear()
        self.waiting = False
        self.stopped = None
        for lo in range(0, 0x80000, 0x10000):    # internal RAM
            self.cpu.poke(lo, bytes(0x10000))
        for a in self._mirrored:
            self.cpu.poke(a, b"\0")
        self.cpu.reset()
        on_update = self.lcd.on_update
        self.lcd.__init__()
        self.lcd.on_update = on_update
        self._exdmac_busy = False
        for s in self.sci.values():
            s.reset()
        self._touch = None
        self._adc_busy = [False, False]
        card, trace = self.sdhi.card, self.sdhi.trace
        self.sdhi.__init__(self, trace)
        if card is not None:
            card.rca, card.app, card.state = 0, False, 0
            self.sdhi.card = card
        self.sdhi._sync()
        # A flash with no program in it (erased, or a write that stopped before the vectors at
        # the top were reached): the CPU would fetch its reset vector, jump there and fault at
        # once.  The core is not run on such an image (it does not survive executing off the end
        # of memory); the machine reports itself stopped instead.
        vec = int.from_bytes(self.cpu.peek(0xFFFFFFFC, 4), "little")
        if not FLASH_BASE <= vec < 0xFFFFFFFC:
            self.stopped = f"no program: reset vector {vec:08x}"
        elif self.cpu.peek(vec, 2) == b"\xff\xff":
            self.stopped = f"no program: reset vector {vec:08x} points at erased flash"

    # ---- time and events ----------------------------------------------
    @property
    def now(self):
        return self.insns / IPS

    def after(self, seconds, fn, *args):
        self._seq += 1
        heapq.heappush(self._events, (self.insns + max(1, int(seconds * IPS)), self._seq, fn, args))

    # ---- I/O ----------------------------------------------------------
    def _rb(self, a):
        s = self._sci_at.get(a)
        if s:
            return s[0].read(s[1])
        if a == OSCOVFSR:
            g = self.io.get
            return ((~g(0x80032, 1) & 1) | ((~g(0x80033, 1) & 1) << 1) | ((~g(0x8002A, 1) & 1) << 2)
                    | ((~g(0x80036, 0) & 1) << 3) | ((~g(0x80035, 1) & 1) << 4))
        if 0x8C040 <= a < 0x8C060:               # PIDR: outputs read back the latch, inputs the pin
            n = a - 0x8C040
            ddr = self.io.get(0x8C000 + n, 0)
            return (self.io.get(0x8C020 + n, 0) & ddr) | (self.pin_in[n] & ~ddr & 0xFF)
        if a == EXDMAC0 + 0x1E:                  # EDMSTS: ACT while a transfer runs
            return (self.io.get(a, 0) & 0x7F) | (0x80 if self._exdmac_busy else 0)
        if GRPBL0 <= a < GRPBL0 + 8:
            return (self._group_status((a - GRPBL0) // 4) >> (8 * (a & 3))) & 0xFF
        return self.io.get(a, 0)

    def _io_read(self, addr, size):
        if addr >= 0x100000:
            return self.lcd_read(addr, size)
        if 0x8AC00 <= addr < 0x8AE00:
            v = self.sdhi.read(addr - 0x8AC00, size)
            if self.trace and ("R", addr) not in self._seen:
                self._seen.add(("R", addr))
                print(f"[sub-io] R{size} {addr:06x} -> {v:x} pc={self.cpu.pc:08x} (SDHI)", file=sys.stderr)
            return v
        v = 0
        for i in range(size):
            v |= self._rb(addr + i) << (8 * i)
        self.read_counts[addr] += 1
        if self.trace and ("R", addr) not in self._seen:
            self._seen.add(("R", addr))
            print(f"[sub-io] R{size} {addr:06x} -> {v:x} pc={self.cpu.pc:08x}", file=sys.stderr)
        return v

    def _io_write(self, addr, size, val):
        if addr >= 0x100000:
            return self.lcd_write(addr, size, val)
        if self.trace and ("W", addr) not in self._seen:
            self._seen.add(("W", addr))
            print(f"[sub-io] W{size} {addr:06x} <- {val:x} pc={self.cpu.pc:08x}", file=sys.stderr)
        if 0x8AC00 <= addr < 0x8AE00:
            return self.sdhi.write(addr - 0x8AC00, size, val)
        if addr + size > SLIBXR and addr < SLIAR + 0x100:
            self._vectors.clear()
        for i in range(size):
            a = addr + i
            b = (val >> (8 * i)) & 0xFF
            s = self._sci_at.get(a)
            if s:
                s[0].write(s[1], b)
            elif IR <= a < IR + 256:
                self.io[a] = self.io.get(a, 0) & b       # IR flags: only 0 can be written
            elif 0x8C000 <= a < 0x8C040:
                self.io[a] = b
                if self.on_port:
                    n = a & 0x1F
                    self.on_port(n, self.io.get(0x8C020 + n, 0), self.io.get(0x8C000 + n, 0))
            elif a in _TPU_TSR:
                self._put(a, self.io.get(a, 0) & b)      # status flags: only 0 can be written
            elif a == EXDMAC0 + 0x1C or a == EXDMAC0 + 0x1D:
                if a == EXDMAC0 + 0x1C and b & 1 and not self.io.get(a, 0) & 1:
                    self.io[EXDMAC0 + 0x1E] = self.io.get(EXDMAC0 + 0x1E, 0) & ~0x10   # DTE 0->1 clears DTIF
                self.io[a] = b
                self._exdmac_start()
            elif a == EXDMAC0 + 0x1E:
                self.io[a] = self.io.get(a, 0) & b
            elif a in (0x89001, 0x89101):            # ADCSR high byte; ADST reads 1 while a scan runs
                unit = (a >> 8) & 1
                if b & 0x80 and not self._adc_busy[unit] and not b & 0x02:
                    self._adc_start(unit)                # software start (ADST)
                self._put(a, (b & 0x7F) | (0x80 if self._adc_busy[unit] else 0))
            else:
                self.io[a] = b
        if 0x88000 <= addr < 0x88200 or 0xC1200 <= addr < 0xC2000:
            self._timer_scan(_TCNT_OF.get(addr))
        if GENBL0 <= addr < GENBL0 + 8 or IER <= addr < IER + 32:
            self.update_groups()

    # ---- LCD controller on the external bus (CS2) ------------------------
    def lcd_read(self, addr, size):
        return 0

    def lcd_write(self, addr, size, val):
        if self.io.get(0x8C028, 0) & 0x04:       # P82 = D/C
            self.lcd.data(val, size)
        else:
            self.lcd.command(val & 0xFF)

    # ---- EXDMAC0: block transfers from the frame buffer RAM to the LCD ----
    def _exdmac_start(self):
        base = EXDMAC0
        if self._exdmac_busy or not (self.io.get(base + 0x1C, 0) & 1 and self.io.get(base + 0x1D, 0) & 1
                                     and self.io.get(0x82A00, 0) & 1):
            return
        src, dst = self._r(base, 4), self._r(base + 4, 4)
        cra, blocks = self._r(base + 8, 4), self._r(base + 0xC, 2) or 0x10000
        tmd, amd = self._r(base + 0x10, 2), self._r(base + 0x14, 4)
        size = 1 << ((tmd >> 8) & 3)
        words = ((cra >> 16) or 0x400) * blocks if (tmd >> 14) == 2 else (cra & 0xFFFF) or 0x10000
        self.exdmac_log.append((src, dst, words, size))
        del self.exdmac_log[:-100]
        self.exdmac_count += 1
        if 0x06000000 <= dst < 0x07000000 and size == 2 and (amd >> 14) & 3 == 2:
            data = np.frombuffer(self.cpu.peek(src, words * 2), dtype="<u2")
            self.lcd.write_pixels(data)
        else:
            for i in range(words):
                self._mem_write(dst, size, self._mem_read(src + i * size, size))
        self._w(base, 4, src + words * size)
        self._exdmac_busy = True
        self.after(words * EXDMAC_WORD_TIME, self._exdmac_done)

    def _exdmac_done(self):
        base = EXDMAC0
        self._exdmac_busy = False
        self.io[base + 0x1C] = self.io.get(base + 0x1C, 0) & ~1         # DTE off
        self.io[base + 0x1D] = self.io.get(base + 0x1D, 0) & ~1         # SWREQ off
        self.io[base + 0x1E] = self.io.get(base + 0x1E, 0) | 0x10       # EDMSTS.DTIF
        self._w(base + 8, 4, self._r(base + 8, 4) & 0xFFFF0000)
        self._w(base + 0xC, 2, 0)
        if self.io.get(base + 0x13, 0) & 0x10:                          # EDMINT.DTIE
            self.io[IR + 126] = 1
            self._pending.add(126)

    def _put(self, a, b):
        """Set a register byte; registers the CPU reads without a callback are also written to memory."""
        self.io[a] = b
        if a in self._mirrored:
            self.cpu.poke(a, bytes((b,)))

    def _mirror(self, lo, hi):
        """Registers in [lo, hi) are read by the CPU straight from memory (writes still call back)."""
        self.cpu.hook(lo, hi, 2)
        self._mirrored.update(range(lo, hi))
        self.cpu.poke(lo, bytes(self.io.get(a, 0) for a in range(lo, hi)))

    def _r(self, a, n):
        g = self.io.get
        return sum(g(a + i, 0) << (8 * i) for i in range(n))

    def _w(self, a, n, v):
        for i in range(n):
            self.io[a + i] = (v >> (8 * i)) & 0xFF

    # ---- interrupts ---------------------------------------------------
    def raise_irq(self, vec):
        """Peripheral interrupt request: feeds a DMAC channel if one is set up
        for this vector, otherwise latches the IR flag for the CPU."""
        if not self._dma_request(vec):
            self.io[IR + vec] = 1
            self._pending.add(vec)

    def _group_status(self, g):
        if g == 0:
            v = 0
            for s in self.sci.values():
                v |= s.group_bits()
            return v
        return self.sdhi.group_bits()

    def update_groups(self):
        """GROUPBL0/BL1 are level interrupts: IR follows (status & enable)."""
        for g, vec in ((0, VEC_GROUPBL0), (1, VEC_GROUPBL1)):
            if self._group_status(g) & self._r(GENBL0 + 4 * g, 4):
                self.io[IR + vec] = 1
                self._pending.add(vec)
            else:
                self.io[IR + vec] = 0
                self._pending.discard(vec)

    def _dma_request(self, vec):
        if not self.io.get(DMAST, 0) & 1:
            return False
        hit = False
        for ch in range(8):
            base = DMAC + 0x40 * ch
            if not self.io.get(base + 0x1C, 0) & 1 or self.io.get(DMRSR + 4 * ch, 0) != vec:
                continue
            hit = True
            self.dma_counts[ch] += 1
            tmd, amd = self._r(base + 0x10, 2), self._r(base + 0x14, 2)
            size = 1 << ((tmd >> 8) & 3)
            src, dst = self._r(base, 4), self._r(base + 4, 4)
            self._mem_write(dst, size, self._mem_read(src, size))
            sm, dm = (amd >> 14) & 3, (amd >> 6) & 3
            src += size if sm == 2 else -size if sm == 3 else 0
            dst += size if dm == 2 else -size if dm == 3 else 0
            cra = self._r(base + 8, 4)
            count = ((cra & 0xFFFF) - 1) & 0xFFFF
            if count == 0:
                mode, total = tmd >> 14, cra >> 16
                if mode == 1:                       # repeat: rewind the repeat-side address
                    count = total
                    if (tmd >> 12) & 3 == 0:
                        dst -= size * total if dm == 2 else -size * total if dm == 3 else 0
                    elif (tmd >> 12) & 3 == 1:
                        src -= size * total if sm == 2 else -size * total if sm == 3 else 0
                    if self.io.get(base + 0x13, 0) & 0x04:
                        self.io[base + 0x1C] = 0
                        self.io[base + 0x1E] = self.io.get(base + 0x1E, 0) | 0x01
                elif mode == 0:
                    self.io[base + 0x1C] = 0        # normal: transfer ends
                    self.io[base + 0x1E] = self.io.get(base + 0x1E, 0) | 0x10
                if self.io.get(base + 0x13, 0) & 0x1C:
                    v = 120 + min(ch, 4)
                    self.io[IR + v] = 1
                    self._pending.add(v)
            self._w(base, 4, src)
            self._w(base + 4, 4, dst)
            self._w(base + 8, 4, (cra & 0xFFFF0000) | count)
        return hit

    def _mem_read(self, a, n):
        if 0x80000 <= a < 0x100000:
            return self._io_read(a, n)
        return int.from_bytes(self.cpu.peek(a, n), "little")

    def _mem_write(self, a, n, v):
        if 0x80000 <= a < 0x100000:
            self._io_write(a, n, v)
        else:
            self.cpu.load(a, v.to_bytes(n, "little"))

    def _vector_for(self, table, source):
        key = (table, source)
        if key in self._vectors:
            return self._vectors[key]
        found = None
        for vec in range(128, 256):
            if self.io.get(table + vec, 0) == source:
                found = vec
                break
        self._vectors[key] = found
        return found

    def _deliver(self):
        """Hand the highest-priority enabled request to the CPU, if it will take it."""
        io = self.io
        best, bp = None, 0
        for vec in list(self._pending):
            if not io.get(IR + vec):
                self._pending.discard(vec)
            elif io.get(IER + (vec >> 3), 0) >> (vec & 7) & 1:
                p = io.get(IPR + vec, 0) & 15
                if p > bp:
                    best, bp = vec, p
        if best is None:
            return False
        self.waiting = False
        if self.cpu.interrupt(best, bp):
            if best not in (VEC_GROUPBL0, VEC_GROUPBL1):
                io[IR + best] = 0
                self._pending.discard(best)
            self.irq_counts[best] += 1
            return True
        return False

    def _offerable(self):
        io = self.io
        for vec in self._pending:
            if io.get(IR + vec) and io.get(IER + (vec >> 3), 0) >> (vec & 7) & 1 and io.get(IPR + vec, 0) & 15:
                return True
        return False

    # ---- timers -------------------------------------------------------
    def _timer_scan(self, restart=None):
        """Start/stop the periodic events of timers after the firmware wrote a timer register.
        `restart` is the base address of a timer whose counter was written."""
        io = self.io
        st = self._timer_state
        for name, start, bit, base, tier, tgra, table, source in TIMERS:
            on = io.get(start, 0) >> bit & 1
            tcr = io.get(base, 0)
            cclr = (tcr >> 5) & 7
            tcnt = base + (6 if name.startswith("tpu") else 0x10 if name == "mtu6" else 6)
            count = (self._r(base + tgra, 2) + 1) if cclr in (1, 5) else 65536
            period = count * PRESCALE[tcr & 3] / PCLK
            key = (period,) if on else None
            if st.get(name, (None,))[0] != key or (restart == base and on):
                gen = st.get(name, (None, 0))[1] + 1
                st[name] = (key, gen)
                if on:
                    first = ((self._r(base + tgra, 2) - self._r(tcnt, 2)) % 65536 + 1) * PRESCALE[tcr & 3] / PCLK
                    self.after(first, self._timer_fire, name, gen, period, base, tier, table, source)
        for name, start, bit, base, vec, source in CMTS:
            on = io.get(start, 0) >> bit & 1
            period = (self._r(base + 4, 2) + 1) * (8, 32, 128, 512)[io.get(base, 0) & 3] / PCLK
            key = (period,) if on else None
            if st.get(name, (None,))[0] != key or (restart == base and on):
                gen = st.get(name, (None, 0))[1] + 1
                st[name] = (key, gen)
                if on:
                    self.after(period, self._cmt_fire, name, gen, period, base, vec, source)

    def _timer_fire(self, name, gen, period, base, tier, table, source):
        if self._timer_state.get(name, (None, 0))[1] != gen:
            return
        self.after(period, self._timer_fire, name, gen, period, base, tier, table, source)
        t = self.io.get(base + tier, 0)
        if name.startswith("tpu"):
            self._put(base + 5, self.io.get(base + 5, 0) | 1)         # TSR.TGFA
            if t & 0x40:
                self._adc_trigger(name)
        elif t & 0x80:
            self._adc_trigger(name)
        if t & 1:
            vec = self._vector_for(table, source)
            if vec is not None:
                self.raise_irq(vec)

    def _cmt_fire(self, name, gen, period, base, vec, source):
        if self._timer_state.get(name, (None, 0))[1] != gen:
            return
        self.after(period, self._cmt_fire, name, gen, period, base, vec, source)
        if self.io.get(base, 0) & 0x40:
            if vec is None:
                vec = self._vector_for(SLIBXR, source)
            if vec is not None:
                self.raise_irq(vec)

    # ---- touch panel (4-wire resistive on AN118/AN119) -------------------
    def touch(self, x, y):
        """Press the panel at screen position (x, y), 0..319 / 0..239; hold until release()."""
        self._touch = (max(0, min(319, int(x))), max(0, min(239, int(y))))

    def release(self):
        self._touch = None

    @staticmethod
    def _touch_raw(v, low):
        """A/D reading that the firmware's correction (fff367fe / fff3687a) turns into v, or as
        near as it can get: the correction is piecewise (v-low below 1000, v up to 3000, v+add
        above) and cannot produce every value."""
        add = 256 if low == 130 else 276
        if v + low <= 999:
            return v + low
        if v <= 3000:
            return max(v, 1000)
        if v - add >= 3001:
            return min(v - add, 0xEEB)
        return 3000 if v - 3000 < 3001 + add - v else 3001

    def _adc_default(self, unit, ch):
        """Unit 1 follows the touch panel drive pins the firmware sets (P54 P55 P56 P83); everything
        else reads mid-scale."""
        if unit == 1 and ch in (18, 19):
            p5, p8 = self.io.get(0x8C025, 0), self.io.get(0x8C028, 0)
            t = self._touch
            if p5 & 0x40:                        # P56 high: touch detect, AN118 goes high when pressed
                return 0xFFF if t and ch == 18 else 0
            if t is None:
                return 0
            if p8 & 0x08 and ch == 18:           # P83 + P54 driven: X gradient on AN118 (reported as 320 - x)
                return self._touch_raw((320 - t[0]) * 4095 // 320, 130)
            if p5 & 0x20 and ch == 19:           # P55 driven: Y gradient on AN119 (reported as 240 - y)
                return self._touch_raw((240 - t[1]) * 4095 // 240, 120)
            return 0
        return 0x800

    # ---- S12AD ---------------------------------------------------------
    def _adc_trigger(self, name):
        """A timer's A/D trigger (TTGE): start a scan of a unit that has trigger start enabled."""
        for unit in (0, 1):
            base = 0x89000 + 0x100 * unit
            if self.io.get(base + 1, 0) & 0x02 and not self._adc_busy[unit]:      # ADCSR.TRGE
                self._adc_start(unit)

    def _adc_start(self, unit):
        self._adc_busy[unit] = True
        self.after(20e-6, self._adc_done, unit)

    def _adc_done(self, unit):
        base = 0x89000 + 0x100 * unit
        self._adc_busy[unit] = False
        self._put(base + 1, self.io.get(base + 1, 0) & 0x7F)
        self.adc_scans[unit] += 1
        for ch in range(21):
            self._w(base + 0x20 + 2 * ch, 2, self.adc_source(unit, ch) & 0xFFF)
        if self.io.get(base + 1, 0) & 0x10:                 # ADCSR.ADIE
            vec = self._vector_for(SLIBXR, 64 if unit == 0 else 68)
            if vec is not None:
                self.raise_irq(vec)

    # ---- running ------------------------------------------------------
    def step(self, n=20000, chunk=200):
        """Run up to n instructions (less if an event is due sooner)."""
        if self.held:
            self.insns += n
            return
        ev = self._events
        if ev:
            n = max(chunk, min(n, ev[0][0] - self.insns))
        done = 0
        cpu = self.cpu
        while done < n and not self.stopped:
            if not self.waiting:
                if self._pending and self._offerable():
                    cpu.run(chunk)
                else:
                    done += cpu.run_chunks(n - done, chunk) - chunk
                res = cpu.last_result
                if res == CORE_WAIT:
                    self.waiting = True
                elif res != CORE_STEPPED:
                    self.stopped = f"core stop code {res:#x} at pc={self.cpu.pc:08x}"
            done += chunk
            if self._pending:
                self._deliver()
            elif self.waiting:
                done = n
                break
        self.insns += max(done, chunk)
        while ev and ev[0][0] <= self.insns:
            _, _, fn, args = heapq.heappop(ev)
            fn(*args)
        if self._pending:
            self._deliver()

    def run(self, seconds):
        end = self.insns + int(seconds * IPS)
        while self.insns < end and not self.stopped:
            self.step(min(20000, end - self.insns))
        return self.stopped
