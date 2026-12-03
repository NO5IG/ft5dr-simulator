p='sub/ft5dsub/machine.py'
s=open(p).read()
# TSR mirror
s=s.replace('''            elif a in _TPU_TSR:
                self.io[a] = self.io.get(a, 0) & b       # status flags: only 0 can be written''','''            elif a in _TPU_TSR:
                self._put(a, self.io.get(a, 0) & b)      # status flags: only 0 can be written''')
s=s.replace('''            self.io[base + 5] = self.io.get(base + 5, 0) | 1          # TSR.TGFA''','''            self._put(base + 5, self.io.get(base + 5, 0) | 1)         # TSR.TGFA''')
# ADCSR mirror
s=s.replace('''        if a in (0x89001, 0x89101):              # ADCSR high byte: ADST reads 1 while a scan runs
            return (self.io.get(a, 0) & 0x7F) | (0x80 if self._adc_busy[(a >> 8) & 1] else 0)
''','')
s=s.replace('''            elif a in (0x89001, 0x89101):
                self.io[a] = b
                unit = (a >> 8) & 1
                if b & 0x80 and not self._adc_busy[unit] and not b & 0x02:
                    self._adc_start(unit)                # software start (ADST)''','''            elif a in (0x89001, 0x89101):            # ADCSR high byte; ADST reads 1 while a scan runs
                unit = (a >> 8) & 1
                if b & 0x80 and not self._adc_busy[unit] and not b & 0x02:
                    self._adc_start(unit)                # software start (ADST)
                self._put(a, (b & 0x7F) | (0x80 if self._adc_busy[unit] else 0))''')
s=s.replace('''        self._adc_busy[unit] = False
        self.adc_scans[unit] += 1''','''        self._adc_busy[unit] = False
        self._put(base + 1, self.io.get(base + 1, 0) & 0x7F)
        self.adc_scans[unit] += 1''')
s=s.replace('''    def _r(self, a, n):
        g = self.io.get''','''    def _put(self, a, b):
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
        g = self.io.get''')
s=s.replace('''        self.cpu.hook_ext(0x06000000, 0x07000000)
''','''        self.cpu.hook_ext(0x06000000, 0x07000000)
        self._mirrored = set()
        for a in _TPU_TSR:                       # polled in the firmware's delay loops
            self._mirror(a, a + 1)
        self._mirror(0x89000, 0x89002)           # ADCSR of both A/D units: polled for end of scan
        self._mirror(0x89100, 0x89102)
        self._mirror(0x8AC38, 0x8AC3C)           # SDHI SDSTS1: polled for card detect by the main loop
''')
open(p,'w').write(s)
