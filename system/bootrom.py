"""Stand-ins for the boot programs in the two MCUs' ROM: what a firmware updater talks to when
the radio's program switch is in the MAIN or SUB position.

The real boot programs are in mask ROM and are not part of any firmware image, so these are
behavioural models written from Renesas' description of the protocol, not emulated code:

  H8Boot   MAIN (H8SX/1668R group): "standard serial communication interface specifications
           for boot mode", H8SX/1668R hardware manual section 25.13, as summarised in
           docs/flasher/protocol-main.md.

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
    PAGE = 128                                   # "128-byte programming" (manual, 25.13(8))
    DEVICE_CODE = b"7X00"                        # PLACEHOLDER: the real code is not known
    PRODUCT = b"H8SX/1668R"                      # PLACEHOLDER
    CLOCK_MODES = (0x01,)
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
            return 1, self._reply(0x31, bytes(self.CLOCK_MODES))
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
        if c == 0x50:                            # 128-byte programming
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

    def connect(self):
        """A new USB connection: the conversation starts over, the flash stays as it is."""
        self.buf.clear()
        if self.state != "program":              # leaving the programming state needs a reset
            self.state = "sync"
            self.device = self.clock = False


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
            model.connect()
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
