import re
p='/home/grahamc/ft5dr/main/h8sx/api.inc'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''/* Port H.  PH0 = SDA and PH1 = SCL of a bit-banged I2C bus with one 24-series
   EEPROM on it (device address 0xA0, two address bytes, 64 KiB).  The firmware''',
'''/* Port H.  PH0 = SDA and PH1 = SCL of a bit-banged I2C bus with one 1 Mbit
   24-series EEPROM on it (M24M01 class: device address 0xA0 for the lower
   64 KiB and 0xA2 for the upper, two address bytes, 256-byte write pages).  The firmware''')
rep('unsigned char h8_i2cmem[65536];','#define I2CMEM_SIZE 0x20000\nunsigned char h8_i2cmem[I2CMEM_SIZE];')
rep('''      if ((b & 0xfe) != 0xa0) { i2c.active = 0; break; }
      if (b & 1) { i2c.tx = 1; i2c.data = h8_i2cmem[i2c.addr]; }''',
'''      if ((b & 0xfc) != 0xa0) { i2c.active = 0; break; }
      i2c.addr = (i2c.addr & 0xffff) | ((b & 2) << 15);
      if (b & 1) { i2c.tx = 1; i2c.data = h8_i2cmem[i2c.addr]; }''')
rep('''    case 1: i2c.addr = (i2c.addr & 0x00ff) | (b << 8); i2c.phase = 2; break;
    case 2: i2c.addr = (i2c.addr & 0xff00) | b; i2c.addr0 = i2c.addr; i2c.phase = 3; break;
    default:
      h8_i2cmem[i2c.addr] = b;
      i2c.addr = (i2c.addr + 1) & 0xffff;''',
'''    case 1: i2c.addr = (i2c.addr & 0x100ff) | (b << 8); i2c.phase = 2; break;
    case 2: i2c.addr = (i2c.addr & 0x1ff00) | b; i2c.addr0 = i2c.addr; i2c.phase = 3; break;
    default:
      h8_i2cmem[i2c.addr] = b;
      i2c.addr = (i2c.addr & 0x1ff00) | ((i2c.addr + 1) & 0xff);    /* stays inside the page */''')
rep('''fprintf (stderr, "[i2c] %s addr=%04x n=%d pc=%06x\\n"''','''fprintf (stderr, "[i2c] %s addr=%05x n=%d pc=%06x\\n"''')
rep('''                  i2c.addr = (i2c.addr + 1) & 0xffff;
                  i2c.data''','''                  i2c.addr = (i2c.addr + 1) & (I2CMEM_SIZE - 1);
                  i2c.data''')
open(p,'w').write(s)
p='/home/grahamc/ft5dr/main/h8sx/h8sx.py'
s=open(p).read()
rep('''        """The built-in 24-series I2C EEPROM on PH0/PH1 (64 KiB), as a ctypes array."""
        self.lib.h8_i2cmem_buf.restype = ctypes.POINTER(ctypes.c_ubyte * 65536)''','''        """The built-in 24-series I2C EEPROM on PH0/PH1 (128 KiB), as a ctypes array."""
        self.lib.h8_i2cmem_buf.restype = ctypes.POINTER(ctypes.c_ubyte * 0x20000)''')
open(p,'w').write(s)
p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
rep('''        ctypes.memset(self.nvram, 0xFF, 65536)''','''        ctypes.memset(self.nvram, 0xFF, NVRAM_SIZE)''')
rep('''            ctypes.memmove(self.nvram, bytes(nvram[:65536]), min(len(nvram), 65536))''','''            ctypes.memmove(self.nvram, bytes(nvram[:NVRAM_SIZE]), min(len(nvram), NVRAM_SIZE))''')
rep('''                data = open(nvram, "rb").read()[:65536]''','''                data = open(nvram, "rb").read()[:NVRAM_SIZE]''')
rep('''SLEEP_OP = b"\\x01\\x80"''','''NVRAM_SIZE = 0x20000       # 1 Mbit I2C EEPROM
SLEEP_OP = b"\\x01\\x80"''')
rep("nvram                            the 64 KiB I2C EEPROM's contents","nvram                            the 128 KiB I2C EEPROM's contents")
open(p,'w').write(s)
