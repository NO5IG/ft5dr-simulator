"""RX64M SD host interface (SDHI, 0x8AC00) with an SDHC card model behind it.

Adapted from the FTDX10 simulator's RZ/A1 SDHI model: the same Renesas IP with 32-bit registers.
Data moves through SDBUFR 32 bits at a time, by the CPU or by DMAC3 (activation source SBFAI,
vector 44), which is how this firmware sets it up (fff8a19e).  Card-detect and access interrupts
are GROUPBL1 bits 3 (CDETI) and 4 (CACI)."""
import sys

BASE = 0x8AC00
CMD, ARG, STOP, BLKCNT, RSP10, RSP32, RSP54, RSP76 = 0x00, 0x08, 0x10, 0x14, 0x18, 0x20, 0x28, 0x30
STS1, STS2, IMSK1, IMSK2, CLKCR, SIZE, OPT = 0x38, 0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50
ERSTS1, ERSTS2, BUFR, DMAEN, SOFTRST, VER, SWAP = 0x58, 0x5C, 0x60, 0x1B0, 0x1C0, 0x1C4, 0x1E0

I1_RESP, I1_ACCESS, I1_REMOVE, I1_INSERT, I1_CD, I1_WP = 0x0001, 0x0004, 0x0008, 0x0010, 0x0020, 0x0080
I1_DAT3_REMOVE, I1_DAT3_INSERT, I1_DAT3 = 0x0100, 0x0200, 0x0400
I2_TIMEOUT, I2_DAT0, I2_BRE, I2_BWE, I2_CLKEN, I2_CBSY = 0x0040, 0x0080, 0x0100, 0x0200, 0x2000, 0x4000
VEC_SBFAI = 44


class SDCard:
    """An SDHC card: 512-byte blocks addressed by block number."""

    CID = bytes([0x1B, 0x53, 0x4D, 0x53, 0x49, 0x4D, 0x53, 0x44, 0x10, 0x12, 0x34, 0x56, 0x78, 0x01, 0x4A, 0x01])

    def __init__(self, image, writable=True):
        self.image = image                  # bytearray or mmap
        self.blocks = len(image) // 512
        self.writable = writable
        self.rca = 0
        self.app = False
        self.state = 0
        self.reads = self.writes = 0
        self.on_write = None                # callable(): a block was written (system/peripherals.py syncs on it)

    def _csd(self):
        c_size = self.blocks // 1024 - 1
        return bytes([0x40, 0x0E, 0x00, 0x32, 0x5B, 0x59, 0x00, (c_size >> 16) & 0x3F, (c_size >> 8) & 0xFF,
                      c_size & 0xFF, 0x7F, 0x80, 0x0A, 0x40, 0x00, 0x01])

    def status(self):
        return (self.state << 9) | 0x100 | (0x20 if self.app else 0)

    def command(self, index, arg, app):
        """-> (response kind, value, read data or ("read", lba), ("write", lba) or None)."""
        self.app, was_app = False, self.app and app
        if app and not was_app:
            app = False
        if app:
            if index == 41:
                self.state = 1
                return "r3", 0xC0FF8000, None, None
            if index == 51:
                return "r1", self.status(), bytes([0x02, 0x35, 0x80, 0x00, 0, 0, 0, 0]), None
            if index == 13:
                return "r1", self.status(), bytes(64), None
            if index == 22:
                return "r1", self.status(), bytes(4), None
            if index in (6, 23, 42):
                return "r1", self.status(), None, None
            return None, 0, None, None
        if index == 0:
            self.state, self.rca = 0, 0
            return None, 0, None, None
        if index == 8:
            return "r1", arg & 0xFFF, None, None
        if index == 55:
            self.app = True
            return "r1", self.status() | 0x20, None, None
        if index == 2:
            self.state = 2
            return "r2", self.CID, None, None
        if index == 3:
            self.rca, self.state = 0x1234, 3
            return "r1", (self.rca << 16) | 0x0500, None, None
        if index == 9:
            return "r2", self._csd(), None, None
        if index == 10:
            return "r2", self.CID, None, None
        if index == 7:
            self.state = 4 if (arg >> 16) == self.rca and self.rca else 3
            return "r1", self.status(), None, None
        if index in (12, 13, 16):
            return "r1", self.status(), None, None
        if index == 6:
            st = bytearray(64)
            st[0:2] = b"\x00\x64"
            for g in range(6):
                st[2 + 2 * g:4 + 2 * g] = b"\x80\x03" if g == 5 else b"\x80\x01"
            st[16] = arg & 0x0F if (arg & 0x0F) in (0, 1) else 0x0F
            return "r1", self.status(), bytes(st), None
        if index in (17, 18):
            return "r1", self.status(), ("read", arg), None
        if index in (24, 25):
            return "r1", self.status(), None, ("write", arg)
        if index in (32, 33, 38):
            return "r1", self.status(), None, None
        return None, 0, None, None

    def read_block(self, lba):
        self.reads += 1
        if lba >= self.blocks:
            return bytes(512)
        return bytes(self.image[lba * 512:lba * 512 + 512])

    def write_block(self, lba, data):
        self.writes += 1
        if lba < self.blocks and self.writable:
            self.image[lba * 512:lba * 512 + 512] = data
            if self.on_write:
                self.on_write()


class SDHI:
    def __init__(self, machine, trace=False):
        self.m = machine
        self.card = None
        self.trace = trace
        self.r = {IMSK1: 0x031D, IMSK2: 0x8B7F, CLKCR: 0x0020, SIZE: 0x0200, OPT: 0x40EE, SOFTRST: 0x0007,
                  VER: 0x820B}
        self.info1 = 0
        self.info2 = I2_CLKEN | I2_DAT0
        self.rsp = [0] * 8
        self.buf = bytearray()
        self.rpos = 0
        self.xfer = None
        self.wbuf = bytearray()
        self.commands = []                  # (index (+100 for ACMD), argument) history
        self._pumping = False

    # ---- card presence ----------------------------------------------------
    def insert(self, card):
        self.card = card
        self.info1 |= I1_INSERT | I1_DAT3_INSERT
        self._sync()

    def eject(self):
        self.card = None
        self.info1 |= I1_REMOVE | I1_DAT3_REMOVE
        self.xfer = None
        self._sync()

    def _info1(self):
        present = I1_CD | I1_DAT3 | I1_WP if self.card else 0
        return (self.info1 & ~(I1_CD | I1_DAT3 | I1_WP)) | present

    def _info2(self):
        v = self.info2 & ~(I2_BRE | I2_BWE)
        if self.buf:
            v |= I2_BRE
        if self.xfer and self.xfer["kind"] == "write":
            v |= I2_BWE
        return v

    def group_bits(self):
        """GROUPBL1 status bits: 3 = CDETI (card detect), 4 = CACI (card access)."""
        i1 = self._info1() & ~self.r.get(IMSK1, 0) & 0x031D
        i2 = self._info2() & ~self.r.get(IMSK2, 0) & 0x807F
        return (0x08 if i1 & 0x0318 else 0) | (0x10 if (i1 & 0x0005) or i2 else 0)

    def _sync(self):
        """Publish SDSTS1 (the CPU reads it straight from memory) and the interrupt lines."""
        m = self.m
        v = self._info1()
        for i in range(4):
            m._put(BASE + STS1 + i, (v >> (8 * i)) & 0xFF)
        m.update_groups()
        self._pump()

    def _pump(self):
        """In DMA mode each word waiting in / wanted by SDBUFR is a buffer-access request (SBFAI),
        which DMAC3 serves."""
        if self._pumping or not self.r.get(DMAEN, 0) & 2:
            return
        self._pumping = True
        try:
            n = 0
            while n < 4096 and (self.buf or (self.xfer and self.xfer["kind"] == "write")):
                if not self.m._dma_request(VEC_SBFAI):
                    break
                n += 1
        finally:
            self._pumping = False

    # ---- commands ---------------------------------------------------------
    def _command(self, cmd):
        index, app = cmd & 0x3F, (cmd >> 6) & 3 == 1
        arg = self.r.get(ARG, 0)
        self.commands.append((index + (100 if app else 0), arg))
        del self.commands[:-200]
        self.info1 &= ~(I1_RESP | I1_ACCESS)
        self.info2 &= ~(I2_BRE | I2_BWE | 0x7F)
        self.buf, self.rpos, self.xfer = bytearray(), 0, None
        self.wbuf = bytearray()
        if not self.card:
            self.info2 |= I2_TIMEOUT
            return
        kind, value, rdata, wdata = self.card.command(index, arg, app)
        if self.trace:
            print(f"[sdhi] {'A' if app else ''}CMD{index} arg={arg:08x} -> {kind} "
                  f"{value if not isinstance(value, int) else hex(value)}", file=sys.stderr)
        if kind is None and index != 0:
            self.info2 |= I2_TIMEOUT
            return
        if kind == "r2":
            v = int.from_bytes(value[:15], "big")
            self.rsp = [(v >> (16 * k)) & 0xFFFF for k in range(8)]
        elif kind:
            self.rsp = [value & 0xFFFF, value >> 16] + [0] * 6
        self.info1 |= I1_RESP
        count = self.r.get(BLKCNT, 1) if self.r.get(STOP, 0) & 0x100 else None
        if isinstance(rdata, tuple):
            multi = index == 18
            self.xfer = dict(kind="read", lba=rdata[1], left=(count or 1) if multi else 1,
                             open=multi and count is None)
            self._next_read_block()
        elif rdata is not None:
            self.xfer = dict(kind="data", left=0, open=False)
            self.buf, self.rpos = bytearray(rdata), 0
        elif wdata is not None:
            multi = index == 25
            self.xfer = dict(kind="write", lba=wdata[1], left=(count or 1) if multi else 1,
                             open=multi and count is None)

    def _next_read_block(self):
        x = self.xfer
        self.buf, self.rpos = bytearray(self.card.read_block(x["lba"])), 0
        x["lba"] += 1
        x["left"] -= 1

    def _block_read_done(self):
        x = self.xfer
        if x and x["kind"] == "read" and (x["left"] > 0 or x["open"]):
            self._next_read_block()
        else:
            self.xfer = None
            self.info1 |= I1_ACCESS

    def _block_written(self, data):
        x = self.xfer
        self.card.write_block(x["lba"], bytes(data))
        x["lba"] += 1
        x["left"] -= 1
        if not (x["left"] > 0 or x["open"]):
            self.xfer = None
            self.info1 |= I1_ACCESS

    # ---- registers --------------------------------------------------------
    def read(self, off, size):
        if off == STS1:
            return self._info1()
        if off == STS2:
            return self._info2()
        if RSP10 <= off < RSP10 + 0x20:
            k = (off - RSP10) // 8 * 2
            return self.rsp[k] | (self.rsp[k + 1] << 16)
        if off == BUFR:
            v = int.from_bytes(self.buf[self.rpos:self.rpos + 4].ljust(4, b"\0"), "little")
            self.rpos += 4
            if self.buf and self.rpos >= len(self.buf):
                self.buf = bytearray()
                self._block_read_done()
                self._sync()
            return v
        return self.r.get(off, 0)

    def write(self, off, size, value):
        if off == STS1:
            self.info1 &= value | I1_CD | I1_DAT3 | I1_WP       # write 0 to clear
        elif off == STS2:
            self.info2 = (self.info2 & (value | I2_CLKEN | I2_DAT0 | I2_CBSY)) | I2_CLKEN | I2_DAT0
        elif off == CMD:
            self.r[off] = value
            self._command(value)
        elif off == STOP:
            self.r[off] = value
            if value & 1 and self.xfer:
                self.xfer = None
                self.buf = bytearray()
                self.info1 |= I1_ACCESS
        elif off == BUFR:
            if self.xfer and self.xfer["kind"] == "write":
                self.wbuf += (value & 0xFFFFFFFF).to_bytes(4, "little")
                if len(self.wbuf) >= 512:
                    data, self.wbuf = self.wbuf[:512], self.wbuf[512:]
                    self._block_written(data)
        elif off == SOFTRST:
            self.r[off] = value
            if not value & 1:
                self.info1 &= I1_INSERT | I1_REMOVE
                self.info2 = I2_CLKEN | I2_DAT0
                self.xfer = None
        else:
            self.r[off] = value
        self._sync()
