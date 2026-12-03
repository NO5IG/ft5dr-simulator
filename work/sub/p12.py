p='sub/ft5dsub/link.py'
s=open(p).read()
s=s.replace('''            if (sum(b[:4]) & 0xFFFF) != ((b[4] << 8) | b[5]):''','''            if b[0] < 0xE0 or (sum(b[:4]) & 0xFFFF) != ((b[4] << 8) | b[5]):''')
s=s.replace('''                del b[0]                 # not a header: resynchronise
                self.errors += 1
                continue''','''                if b[0]:
                    self.errors += 1
                del b[0]                 # pad byte (the SUB sends six 00 after each frame) or noise
                continue''')
s=s.replace('''      T = E0 touch, E1 GPS sentence, E2 error/status, E3 acknowledge, FF data-block reply.''','''      T = E0 touch, E1 GPS sentence, E2 error/status, E3 acknowledge, FF data-block reply.
      Six 00 bytes follow every frame.''')
open(p,'w').write(s)
p='sub/ft5dsub/machine.py'
s=open(p).read()
old=s[s.index('    @staticmethod\n    def _touch_raw'):s.index('    def _adc_default')]
new='''    @staticmethod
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

'''
s=s.replace(old,new)
open(p,'w').write(s)
