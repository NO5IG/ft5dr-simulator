p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''        if a in (0xFFFBA4, 0xFFFBA8):                  # PHDR / PHDDR: I2C bus in the core
            old = self.io[a]
            self.cpu.dev_write(a, b)
            if wh and a == 0xFFFBA4 and not self.cpu.lib.h8_ph_pass:
                wh(old, b)
''','''        if a in (0xFFFBA4, 0xFFFBA8):                  # PHDR / PHDDR: I2C bus in the core
            if wh and self.io[a] == b:
                # The core has stored the byte already and is telling us that
                # one of the bits it does not handle itself has changed.
                old = self._ph_old.value
                if old != b:
                    wh(old, b)
            else:
                self.cpu.dev_write(a, b)               # a wider access; the core calls back if need be
''')
rep('''        self.analog = self.cpu.analog()''','''        self._ph_old = ctypes.c_ubyte.in_dll(self.cpu.lib, "h8_ph_old")
        self.analog = self.cpu.analog()''')
open(p,'w').write(s)
p='/home/grahamc/ft5dr/main/h8sx/api.inc'
s=open(p).read()
rep('''unsigned char h8_ph_ext = 0xff, h8_ph_pass;''','''unsigned char h8_ph_ext = 0xff, h8_ph_pass, h8_ph_old;''')
rep('''      if (addr == PHDR && ((old ^ v) & h8_ph_pass))
        h8_io_write (addr, 1, v);''','''      if (addr == PHDR && ((old ^ v) & h8_ph_pass))
        {
          h8_ph_old = old;
          h8_io_write (addr, 1, v);
        }''')
open(p,'w').write(s)
