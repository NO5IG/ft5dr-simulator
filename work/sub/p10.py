p='sub/ft5dsub/machine.py'
s=open(p).read()
s=s.replace('''        if addr >= 0x100000:
            return self.lcd_read(addr, size)
''','''        if addr >= 0x100000:
            return self.lcd_read(addr, size)
        if 0x8AC00 <= addr < 0x8AE00:
            v = self.sdhi.read(addr - 0x8AC00, size)
            if self.trace and ("R", addr) not in self._seen:
                self._seen.add(("R", addr))
                print(f"[sub-io] R{size} {addr:06x} -> {v:x} pc={self.cpu.pc:08x} (SDHI)", file=sys.stderr)
            return v
''')
s=s.replace('''        if addr + size > SLIBXR and addr < SLIAR + 0x100:
            self._vectors.clear()
''','''        if 0x8AC00 <= addr < 0x8AE00:
            return self.sdhi.write(addr - 0x8AC00, size, val)
        if addr + size > SLIBXR and addr < SLIAR + 0x100:
            self._vectors.clear()
''')
s=s.replace('''            return v
        return 0

    def update_groups(self):''','''            return v
        return self.sdhi.group_bits()

    def update_groups(self):''')
s=s.replace('''        self._timer_state = {}
''','''        self._timer_state = {}
        self.sdhi = SDHI(self)
''')
s=s.replace('''from ft5dsub.lcd import LCD          # noqa: E402
''','''from ft5dsub.lcd import LCD          # noqa: E402
from ft5dsub.sdhi import SDHI, SDCard  # noqa: E402
''')
open(p,'w').write(s)
