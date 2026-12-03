p='sub/ft5dsub/machine.py'
s=open(p).read()
s=s.replace('''    def _adc_trigger(self, name):
        pass
''','''    # ---- S12AD ---------------------------------------------------------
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
        self.adc_scans[unit] += 1
        for ch in range(21):
            self._w(base + 0x20 + 2 * ch, 2, self.adc_source(unit, ch) & 0xFFF)
        if self.io.get(base + 1, 0) & 0x10:                 # ADCSR.ADIE
            vec = self._vector_for(SLIBXR, 64 if unit == 0 else 68)
            if vec is not None:
                self.raise_irq(vec)
''')
s=s.replace('''        if GRPBL0 <= a < GRPBL0 + 8:''','''        if a in (0x89001, 0x89101):              # ADCSR high byte: ADST reads 1 while a scan runs
            return (self.io.get(a, 0) & 0x7F) | (0x80 if self._adc_busy[(a >> 8) & 1] else 0)
        if GRPBL0 <= a < GRPBL0 + 8:''')
s=s.replace('''            else:
                self.io[a] = b
        if GENBL0''','''            elif a in (0x89001, 0x89101):
                self.io[a] = b
                unit = (a >> 8) & 1
                if b & 0x80 and not self._adc_busy[unit] and not b & 0x02:
                    self._adc_start(unit)                # software start (ADST)
            else:
                self.io[a] = b
        if GENBL0''')
s=s.replace('''        self._timer_state = {}
''','''        self._timer_state = {}
        self._adc_busy = [False, False]
        self.adc_scans = [0, 0]
''')
open(p,'w').write(s)
