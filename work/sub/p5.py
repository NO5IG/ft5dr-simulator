p='sub/ft5dsub/machine.py'
s=open(p).read()
a=s.index('    # ---- LCD controller on the external bus')
b=s.index('    def _r(self, a, n):')
s=s[:a]+'''    # ---- LCD controller on the external bus (CS2) ------------------------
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

'''+s[b:]
s=s.replace('''        if a in (0x89001, 0x89101):              # ADCSR''','''        if a == EXDMAC0 + 0x1E:                  # EDMSTS: ACT while a transfer runs
            return (self.io.get(a, 0) & 0x7F) | (0x80 if self._exdmac_busy else 0)
        if a in (0x89001, 0x89101):              # ADCSR''')
s=s.replace('''            elif a in (0x89001, 0x89101):
                self.io[a] = b''','''            elif a == EXDMAC0 + 0x1C or a == EXDMAC0 + 0x1D:
                if a == EXDMAC0 + 0x1C and b & 1 and not self.io.get(a, 0) & 1:
                    self.io[EXDMAC0 + 0x1E] = self.io.get(EXDMAC0 + 0x1E, 0) & ~0x10   # DTE 0->1 clears DTIF
                self.io[a] = b
                self._exdmac_start()
            elif a == EXDMAC0 + 0x1E:
                self.io[a] = self.io.get(a, 0) & b
            elif a in (0x89001, 0x89101):
                self.io[a] = b''')
s=s.replace('''        self.lcd_log = []
''','''        self.lcd = LCD()
        self._exdmac_busy = False
        self.exdmac_log = []
''')
s=s.replace('''DMAC, DMAST = 0x82000, 0x82200
''','''DMAC, DMAST = 0x82000, 0x82200
EXDMAC0 = 0x82800
EXDMAC_WORD_TIME = 125e-9      # assumed: 6 bus clocks at 48 MHz for a read + write of one pixel
''')
s=s.replace('''from rx import RX, PC, PSW           # noqa: E402
''','''from rx import RX, PC, PSW           # noqa: E402
sys.path.insert(0, os.path.join(HERE, ".."))
import numpy as np                   # noqa: E402
from ft5dsub.lcd import LCD          # noqa: E402
''')
open(p,'w').write(s)
