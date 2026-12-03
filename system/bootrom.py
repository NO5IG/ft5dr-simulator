"""Stand-ins for the boot programs in the two MCUs' ROM: what a firmware updater talks to when
the radio's program switch is in the MAIN or SUB position.

The real boot programs are in mask ROM and are not part of any firmware image, so these are
behavioural models written from Renesas' description of the protocol, not emulated code:

  H8Boot   MAIN (H8SX/1668R group): "standard serial communication interface specifications
           for boot mode", H8SX/1668R hardware manual section 25.13, as summarised in
           docs/flasher/protocol-main.md.
  RXBoot   SUB (RX64M class): no Renesas document was used; the model follows what Yaesu's
           updater sends and accepts (docs/flasher/protocol-sub.md) and a third-party
           programmer's description of the same protocol.

A model takes the bytes the host sends (feed) and returns the bytes the device answers; `flash`
is the program flash it works on.  `serve` puts a model behind a TCP port, a byte pipe in each
direction like the two bulk endpoints of the USB boot device.

What a model can and cannot show: that a flasher follows the protocol as documented and writes
the right bytes to the right addresses.  It cannot show that the real ROM behaves as documented;
values a radio would have to tell us (device code, product name) are placeholders, marked below.
"""
import socket
import threading

ACK = 0x06


def _sum(data):
    """The byte that makes the sum of `data` plus itself 0 mod 256."""
    return (-sum(data)) & 0xFF


class H8Boot:
    """Boot mode of the H8SX/1668R group, USB flavour (no bit-rate adjustment phase)."""

    SIZE = 0x100000
    # As a real FT5DR answered on 2026-12-03 (docs/flasher/hardware-log.md):
    PAGE = 1024                                  # programming unit inquiry: 37 02 04 00
    DEVICE_CODE = b"4C01"                        # supported device inquiry
    PRODUCT = b"R5F61658R"
    CLOCK_MODES = (0x00, 0x01)                   # clock mode inquiry: 31 03 02 00 01
    INPUT_MHZ = (8.0, 18.0)                      # accepted input clock range, MHz

    def __init__(self, flash=None):
        self.flash = bytearray(flash if flash is not None else b"\xff" * self.SIZE)
        assert len(self.flash) == self.SIZE
        self.state = "sync"                      # sync, inquiry, rate_confirm, program
        self.device = self.clock = False
        self.selected = False                    # user MAT programming selected (43)
        self.erased = False
        self.status = (0x11, 0x00)               # for the status inquiry 4F
        self.buf = bytearray()
        self.log = []                            # (command byte, reply bytes)
        self.pages = 0

    # ---- helpers ---------------------------------------------------------------------------
    def _reply(self, cmd, data):
        """Response with a size byte: code, size, data, SUM."""
        body = bytes([cmd, len(data)]) + bytes(data)
        return body + bytes([_sum(body)])

    def _err(self, cmd, code):
        self.status = (self.status[0], code)
        return bytes([0x80 | cmd, code])

    def _need(self, n):
        return len(self.buf) >= n

    # ---- the byte stream ---------------------------------------------------------------------
    def feed(self, data):
        """Bytes from the host; returns the bytes the device sends back."""
        self.buf += bytes(data)
        out = bytearray()
        while self.buf:
            n, reply = self._step()
            if n == 0:
                break                            # command incomplete: wait for more
            cmd = self.buf[0]
            del self.buf[:n]
            self.log.append((cmd, bytes(reply)))
            out += reply
        return bytes(out)

    def _step(self):
        """(bytes consumed, reply) for the command at the head of the buffer; (0, b'') = wait."""
        b, c = self.buf, self.buf[0]
        if self.state == "sync":
            if c != 0x55:
                return 1, b"\xff"
            self.state = "inquiry"
            return 1, b"\xe6"
        if self.state == "rate_confirm":
            self.state = "inquiry2" if c == ACK else "inquiry"
            return 1, (bytes([ACK]) if c == ACK else b"\xff")
        if self.state in ("inquiry", "inquiry2"):
            return self._inquiry(b, c)
        return self._program(b, c)

    def _inquiry(self, b, c):
        if c == 0x55:
            return 1, b"\xe6"
        if c == 0x20:                            # supported device inquiry
            dev = bytes([len(self.DEVICE_CODE) + len(self.PRODUCT)]) + self.DEVICE_CODE + self.PRODUCT
            return 1, self._reply(0x30, bytes([1]) + dev)
        if c == 0x10:                            # device selection
            if not self._need(2) or not self._need(3 + b[1]):
                return 0, b""
            n = 3 + b[1]
            if sum(b[:n]) & 0xFF:
                return n, self._err(0x10, 0x11)
            if bytes(b[2:n - 1]) != self.DEVICE_CODE:
                return n, self._err(0x10, 0x21)
            self.device = True
            return n, bytes([ACK])
        if c == 0x21:                            # clock mode inquiry
            return 1, self._reply(0x31, bytes([len(self.CLOCK_MODES)]) + bytes(self.CLOCK_MODES))
        if c == 0x11:                            # clock mode selection
            if not self._need(4):
                return 0, b""
            if sum(b[:4]) & 0xFF:
                return 4, self._err(0x11, 0x11)
            if b[1] != 1 or b[2] not in self.CLOCK_MODES:
                return 4, self._err(0x11, 0x22)
            self.clock = True
            return 4, bytes([ACK])
        if c == 0x22:                            # multiplication ratio inquiry: two clocks, x1 each
            return 1, self._reply(0x32, bytes([2, 1, 1, 1, 1]))
        if c == 0x23:                            # operating frequency inquiry: 8.00-18.00 MHz, twice
            lo, hi = (int(f * 100) for f in self.INPUT_MHZ)
            r = bytes([lo >> 8, lo & 0xFF, hi >> 8, hi & 0xFF])
            return 1, self._reply(0x33, bytes([2]) + r + r)
        if c == 0x24:                            # user boot MAT information: none modelled
            return 1, self._reply(0x34, bytes([0]))
        if c == 0x25:                            # user MAT information: one area, 0 - 0xFFFFF
            return 1, self._reply(0x35, bytes([1]) + (0).to_bytes(4, "big") + (self.SIZE - 1).to_bytes(4, "big"))
        if c == 0x26:                            # erased block information: one block (simplified)
            return 1, self._reply(0x36, bytes([1]) + (0).to_bytes(4, "big") + (self.SIZE - 1).to_bytes(4, "big"))
        if c == 0x27:                            # programming unit inquiry
            return 1, self._reply(0x37, self.PAGE.to_bytes(2, "big"))
        if c == 0x4F:                            # boot program status inquiry
            return 1, self._reply(0x5F, bytes(self.status))
        if c == 0x3F:                            # new bit rate selection
            if not self._need(2) or not self._need(3 + b[1]):
                return 0, b""
            n = 3 + b[1]
            if sum(b[:n]) & 0xFF:
                return n, self._err(0x3F, 0x11)
            if not (self.device and self.clock):
                return n, self._err(0x3F, 0x24)
            mhz = int.from_bytes(b[4:6], "big") / 100
            if not self.INPUT_MHZ[0] <= mhz <= self.INPUT_MHZ[1]:
                return n, self._err(0x3F, 0x25)
            if b[6] != 2 or any(m != 1 for m in b[7:9]):
                return n, self._err(0x3F, 0x26)
            self.state = "rate_confirm"
            return n, bytes([ACK])
        if c == 0x40:                            # transition to the programming/erasing state
            if self.state != "inquiry2":
                return 1, self._err(0x40, 0x51)  # (the code for "erase error"; nothing was erased)
            self.flash[:] = b"\xff" * self.SIZE  # user MAT erased before the answer
            self.erased = True
            self.state = "program"
            self.status = (0x3F, 0x00)
            return 1, bytes([ACK])
        return 1, bytes([0x80, c])               # command error

    def _program(self, b, c):
        if c == 0x43:                            # user MAT programming selection
            self.selected = True
            return 1, bytes([ACK])
        if c == 0x50:                            # programming, one unit (PAGE bytes)
            if not self._need(5):
                return 0, b""
            addr = int.from_bytes(b[1:5], "big")
            n = 6 if addr == 0xFFFFFFFF else 6 + self.PAGE
            if not self._need(n):
                return 0, b""
            if sum(b[:n]) & 0xFF:
                return n, self._err(0x50, 0x11)
            if not self.selected:
                return n, bytes([0x80, c])
            if addr == 0xFFFFFFFF:               # end of programming
                self.selected = False
                return n, bytes([ACK])
            if addr % self.PAGE or addr + self.PAGE > self.SIZE:
                return n, self._err(0x50, 0x2A)
            for i, v in enumerate(b[5:n - 1]):   # programming only clears bits
                self.flash[addr + i] &= v
            self.pages += 1
            return n, bytes([ACK])
        if c == 0x4B:                            # user MAT sum check
            return 1, self._reply(0x5B, (sum(self.flash) & 0xFFFFFFFF).to_bytes(4, "big"))
        if c == 0x4D:                            # user MAT blank check
            return 1, (bytes([ACK]) if all(v == 0xFF for v in self.flash) else self._err(0x4D, 0x52))
        if c == 0x4F:
            return 1, self._reply(0x5F, bytes(self.status))
        return 1, bytes([0x80, c])

    def connect(self, power_on=True):
        """Power applied (the boot program starts over), or just a new USB connection (it does
        not: the programming state is only left by a reset).  The flash stays as it is."""
        self.buf.clear()
        if power_on or self.state != "program":
            self.state = "sync"
            self.device = self.clock = self.selected = False


def serve(model, port=0, host="127.0.0.1", drop_after=None):
    """Put `model` behind a TCP port (one client at a time).  Returns (server socket, thread);
    the port is server.getsockname()[1].  drop_after: close the connection after that many
    host bytes, once: a cable pulled in the middle of an update."""
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    budget = [drop_after]

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            model.connect(power_on=False)
            with conn:
                while True:
                    try:
                        data = conn.recv(4096)
                    except OSError:
                        break
                    if not data:
                        break
                    if budget[0] is not None:
                        if len(data) >= budget[0]:
                            data = data[:budget[0]]
                            budget[0] = None
                            conn.sendall(model.feed(data))
                            break                # pulled
                        budget[0] -= len(data)
                    reply = model.feed(data)
                    if reply:
                        try:
                            conn.sendall(reply)
                        except OSError:
                            break

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return srv, t


class RXBoot:
    """Boot mode of an RX64M-class MCU as Yaesu's SUB updater uses it (docs/flasher/protocol-sub.md):
    framed packets, command 01 LN CMD data SUM 03, data 81 LN CMD data SUM 03|17, status
    81 00 01 RES SUM 03, error 81 00 02 RES|80 ERR SUM 03.

    For the inquiries 38, 32 and 4D the model answers with a status packet, waits for the host to
    send it back, and then sends the data packet: the order the updater's handlers and an
    independent programmer both expect.  What "50 00" erases and what "4D 00" sums on a real chip
    are inferred from the updater; here: the whole code flash."""

    BASE, SIZE = 0xFFC00000, 0x400000
    TYPE = bytes.fromhex("3a00000000000000")     # PLACEHOLDER device type code
    OSA, OSI, CPA, CPI = 24_000_000, 8_000_000, 120_000_000, 8_000_000     # PLACEHOLDER limits

    def __init__(self, flash=None):
        self.flash = bytearray(flash if flash is not None else b"\xff" * self.SIZE)
        assert len(self.flash) == self.SIZE
        self.connect()
        self.erased = False
        self.pages = 0
        self.log = []

    def connect(self, power_on=True):
        self.buf = bytearray()
        self.started = False
        self.step = 0                            # 0 nothing, 1 type read, 2 endian, 3 frequency, 4 synchronised
        self.pending = None                      # (status packet to be echoed, data packet to send then)
        self.wr = None                           # next write address while a write range is open

    @staticmethod
    def _pkt(res, data=b"", last=0x03):
        body = (1 + len(data)).to_bytes(2, "big") + bytes([res]) + bytes(data)
        return b"\x81" + body + bytes([_sum(body), last])

    def _error(self, cmd, code):
        return self._pkt(cmd | 0x80, bytes([code]))

    def _data_after_echo(self, cmd, data):
        status = self._pkt(cmd)
        self.pending = (status, self._pkt(cmd, data))
        return status

    def feed(self, data):
        self.buf += bytes(data)
        out = bytearray()
        while self.buf:
            if not self.started:
                c = self.buf.pop(0)
                if c == 0x55:
                    self.started = True
                    out += b"\xc1"
                continue
            if len(self.buf) < 3:
                break
            ln = int.from_bytes(self.buf[1:3], "big")
            if self.buf[0] not in (0x01, 0x81) or not 1 <= ln <= 0x401:
                self.buf.clear()
                out += self._error(0x00, 0xC1)
                break
            if len(self.buf) < ln + 5:
                break
            pkt = bytes(self.buf[:ln + 5])
            del self.buf[:ln + 5]
            reply = self._packet(pkt, ln)
            self.log.append((pkt[3], reply))
            out += reply
        return bytes(out)

    def _packet(self, pkt, ln):
        first, cmd, data, last = pkt[0], pkt[3], pkt[4:3 + ln], pkt[-1]
        if self.pending is not None:             # the host returns our status packet; then the data
            status, then = self.pending
            self.pending = None
            return then if pkt == status else self._error(cmd, 0xC3)
        if sum(pkt[1:4 + ln]) & 0xFF:
            return self._error(cmd, 0xC2)
        if last not in (0x03, 0x17):
            return self._error(cmd, 0xC1)
        if first == 0x81:                        # a data packet: only inside a write
            if cmd != 0x13 or self.wr is None:
                return self._error(cmd, 0xC3)
            off = self.wr - self.BASE
            if off + len(data) > self.SIZE:
                return self._error(cmd, 0xD0)
            for i, v in enumerate(data):
                self.flash[off + i] &= v
            self.wr += len(data)
            self.pages += 1
            if last == 0x03:
                self.wr = None
            return self._pkt(cmd)
        if cmd == 0x38:
            self.step = max(self.step, 1)
            body = self.TYPE + b"".join(v.to_bytes(4, "big") for v in (self.OSA, self.OSI, self.CPA, self.CPI))
            return self._data_after_echo(cmd, body)
        if cmd == 0x36:
            if self.step < 1 or len(data) != 1 or data[0] not in (0, 1):
                return self._error(cmd, 0xC3 if self.step < 1 else 0xC1)
            self.step = max(self.step, 2)
            return self._pkt(cmd)
        if cmd == 0x32:
            if self.step < 2:
                return self._error(cmd, 0xC3)
            if len(data) != 8 or int.from_bytes(data[:4], "big") > self.OSA or int.from_bytes(data[4:], "big") > self.CPA \
                    or int.from_bytes(data[:4], "big") < self.OSI:
                return self._error(cmd, 0xC1)
            self.step = max(self.step, 3)
            return self._data_after_echo(cmd, (115200).to_bytes(4, "big"))
        if cmd == 0x00:
            if self.step < 3:
                return self._error(cmd, 0xC3)
            self.step = 4
            return self._pkt(cmd)
        if self.step < 4:
            return self._error(cmd, 0xC3)
        if cmd == 0x50:
            self.flash[:] = b"\xff" * self.SIZE
            self.erased = True
            return self._pkt(cmd)
        if cmd == 0x13:
            if len(data) != 8:
                return self._error(cmd, 0xC1)
            start, end = int.from_bytes(data[:4], "big"), int.from_bytes(data[4:], "big")
            if start < self.BASE or end < start or start % 256 or (end + 1) % 256:
                return self._error(cmd, 0xD0)
            self.wr = start
            return self._pkt(cmd)
        if cmd == 0x4D:
            return self._data_after_echo(cmd, (sum(self.flash) & 0xFFFFFFFF).to_bytes(4, "big"))
        return self._error(cmd, 0xC1)
