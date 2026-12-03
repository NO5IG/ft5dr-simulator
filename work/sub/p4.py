p='sub/ft5dsub/machine.py'
s=open(p).read()
s=s.replace('''    def _io_read(self, addr, size):
        v = 0
''','''    def _io_read(self, addr, size):
        if addr >= 0x100000:
            return self.lcd_read(addr, size)
        v = 0
''')
s=s.replace('''    def _io_write(self, addr, size, val):
''','''    def _io_write(self, addr, size, val):
        if addr >= 0x100000:
            return self.lcd_write(addr, size, val)
''')
s=s.replace('''    def _r(self, a, n):''','''    # ---- LCD controller on the external bus (CS2) ------------------------
    def lcd_read(self, addr, size):
        self.lcd_log.append(("R", self.io.get(0x8C028, 0) >> 2 & 1, size, 0, self.cpu.pc))
        return 0

    def lcd_write(self, addr, size, val):
        self.lcd_log.append(("W", self.io.get(0x8C028, 0) >> 2 & 1, size, val, self.cpu.pc))

    def _r(self, a, n):''')
s=s.replace('''        self.cpu.reset()
''','''        self.cpu.hook_ext(0x06000000, 0x07000000)
        self.cpu.reset()
        self.lcd_log = []
''')
open(p,'w').write(s)
