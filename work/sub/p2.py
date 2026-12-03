p='sub/ft5dsub/machine.py'
s=open(p).read()
a=s.index('    # ---- timers ---')
b=s.index('    # ---- S12AD ---')
new='''    # ---- timers -------------------------------------------------------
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
            self.io[base + 5] = self.io.get(base + 5, 0) | 1          # TSR.TGFA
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

'''
s=s[:a]+new+s[b:]
s=s.replace('''        self.after(0.001, self._timer_scan)
''','')
s=s.replace('''            elif a in (0x89001, 0x89101):''','''            elif a in _TPU_TSR:
                self.io[a] = self.io.get(a, 0) & b       # status flags: only 0 can be written
            elif a in (0x89001, 0x89101):''')
s=s.replace('''        if GENBL0 <= addr < GENBL0 + 8 or''','''        if 0x88000 <= addr < 0x88200 or 0xC1200 <= addr < 0xC2000:
            self._timer_scan(_TCNT_OF.get(addr))
        if GENBL0 <= addr < GENBL0 + 8 or''')
s=s.replace('''# SCI channel ->''','''_TPU_TSR = frozenset(0x88115 + 0x10 * n for n in range(6))
_TCNT_OF = {0x88116 + 0x10 * n: 0x88110 + 0x10 * n for n in range(6)}
_TCNT_OF.update({0xC1A10: 0xC1A00, 0x88004: 0x88002, 0x8800A: 0x88008, 0x88014: 0x88012, 0x8801A: 0x88018})
# SCI channel ->''')
open(p,'w').write(s)
