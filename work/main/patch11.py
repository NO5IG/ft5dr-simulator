p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
old='''        for i in range(8):
            self.analog[i] = 0x8000
'''
new='''        for i in range(8):
            self.analog[i] = 0x8000
        self.set_battery(7.4)
'''
assert s.count(old)==1
s=s.replace(old,new)
old='''    def _irq_sense(self, n):'''
new='''    def set_battery(self, volts):
        """Supply voltage on AN0.  The firmware turns the 8-bit reading into tenths of a volt
        with x 0x1AE6 / 65536 (0x348E), so one count is 0.105 V; 10.0 V and up is treated
        differently (0x34AA), presumably as external power."""
        self.analog[0] = min(255, max(0, round(volts / 0.10507))) << 8

    def _irq_sense(self, n):'''
assert s.count(old)==1
s=s.replace(old,new)
open(p,'w').write(s)
