p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''            s, reg = hit
            if reg == 5 and s.ssr & s.RDRF:
                pass
            return s.read(reg)''','''            return hit[0].read(hit[1])''')
rep('''        clear_a = (io[base] >> 5) & 3 == 1 or ((io[base] >> 5) & 7 == 1)
''','''        clear_a = (io[base] >> 5) & 7 == 1             # TCR.CCLR: TCNT cleared by compare match A
''')
rep('''    wdt_overflows = 0
    wdt_resets = False                     # set True to let a watchdog overflow reset the CPU

''','')
rep('''    irq_counts = collections.Counter()

''','')
rep('''        self.wdt_kick = False
        self.irq_pins''','''        self.wdt_kick = False
        self.wdt_overflows = 0
        self.wdt_resets = False            # set True to let a watchdog overflow reset the CPU
        self.irq_counts = collections.Counter()    # vector -> interrupts taken
        self.irq_pins''')
rep('''    def __init__(self, image=None, trace=False, nvram=None):''','''    def __init__(self, image=None, trace=False, nvram=None):
        """image: firmware bytes (default: FT5D_MAIN_v1.21.bin).  nvram: a file to load the
        EEPROM from and save it to, or its contents as bytes (b"" = blank)."""''')
rep('''TSTR: "TSTR", 0xFFFFBD: "TSYR",''','''TSTR: "TSTR", 0xFFFFBD: "TSYR", 0xFFFF68: "DADR0", 0xFFFF69: "DADR1", 0xFFFF6A: "DACR01",''')
open(p,'w').write(s)
