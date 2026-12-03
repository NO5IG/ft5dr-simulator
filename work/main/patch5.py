p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''            if (dmdr >> 0) & 3 != 2 and (dmdr & 3) != 2:   # DTF: 2 = on-chip module interrupt
                continue
            dacr = self._l(base + 0x18)
            size = 1 << ((dmdr >> 12) & 3)             # DTSZ: 0 byte, 1 word, 2 long''',
'''            if (dmdr >> 6) & 3 != 2:                   # DTF: 2 = on-chip module interrupt
                continue
            dacr = self._l(base + 0x18)
            size = 1 << ((dmdr >> 14) & 3)             # DTSZ: 0 byte, 1 word, 2 long''')
rep('''                    if dmdr & 0x00000100 or True:      # DTIE (bit position per manual; see README)
                        m.irq.pulse(128 + ch)''','''                    if dmdr & 0x00000100:              # DTIE
                        m.irq.pulse(128 + ch)''')
rep('''        if self.ssr & self.RDRF and scr & 0x40 and m.dmac.request(self.rxi):
            pass                                       # the DMAC took the byte and cleared RDRF
        if self.ssr & self.TDRE and scr & 0x80 and scr & 0x20 and m.dmac.request(self.txi):
            pass                                       # the DMAC loaded TDR
''','''        if self.ssr & self.RDRF and scr & 0x40 and m.dmac.request(self.rxi):
            self.ssr &= ~self.RDRF                     # the DMAC took the byte
        if self.ssr & self.TDRE and scr & 0x80 and scr & 0x20:
            m.dmac.request(self.txi)                   # the DMAC loads TDR, which clears TDRE
''')
open(p,'w').write(s)
