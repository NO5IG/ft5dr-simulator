s=open('api.inc').read()
a=s.index('/* ---- bit-banged SPI memory on port E')
b=s.index('/* Forget cached decodes')
s=s[:a]+open('/home/grahamc/ft5dr/work/main/devices.inc').read()+s[b:]
open('api.inc','w').write(s)
p=open('h8sx.py').read()
a=p.index('    def analog(self):'); b=p.index('    def load(self')
p=p[:a]+'''    def analog(self):
        """The built-in A/D converter's inputs AN0..AN7 (10-bit, left aligned)."""
        self.lib.h8_analog_buf.restype = ctypes.POINTER(ctypes.c_ushort * 8)
        return self.lib.h8_analog_buf().contents

    def i2cmem(self):
        """The built-in 24-series I2C EEPROM on PH0/PH1 (64 KiB), as a ctypes array."""
        self.lib.h8_i2cmem_buf.restype = ctypes.POINTER(ctypes.c_ubyte * 65536)
        return self.lib.h8_i2cmem_buf().contents

    def dev_read(self, addr):
        """Byte read of a built-in device register (for callers that got a wider access)."""
        return self.lib.h8_dev_read(addr)

    def dev_write(self, addr, v):
        self.lib.h8_dev_write(addr, v & 0xFF)

'''+p[b:]
open('h8sx.py','w').write(p)
