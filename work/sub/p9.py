p='sub/ft5dsub/machine.py'
s=open(p).read()
s=s.replace('''        self.adc_source = lambda unit, ch: 0x800  # 12-bit sample for S12AD unit/channel
''','''        self.adc_source = self._adc_default      # callable(unit, channel) -> 12-bit sample
        self._touch = None                       # (x, y) while the panel is pressed
''')
s=s.replace('''    # ---- S12AD ---------------------------------------------------------
''','''    # ---- touch panel (4-wire resistive on AN118/AN119) -------------------
    def touch(self, x, y):
        """Press the panel at screen position (x, y), 0..319 / 0..239; hold until release()."""
        self._touch = (max(0, min(319, int(x))), max(0, min(239, int(y))))

    def release(self):
        self._touch = None

    @staticmethod
    def _touch_raw(v, low):
        """A/D reading that the firmware's correction (fff367fe / fff3687a) turns into v."""
        if v + low <= 999:
            return v + low
        if v <= 3000:
            return max(v, 1000)
        return min(v - (256 if low == 130 else 276), 0xEEB)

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
''')
open(p,'w').write(s)
