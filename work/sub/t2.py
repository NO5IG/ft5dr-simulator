import sys,struct
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
m=Machine()
m.run(1)
for a,n in ((0x1318c,72),(0x131d4,36),(0x69dd4,8)): print(hex(a), m.cpu.peek(a,n).hex(' ',4))
for p in struct.unpack('<2I',m.cpu.peek(0x69dd4,8)): print(hex(p), m.cpu.peek(p,16))
for n,s in m.sci.items(): print(n, s.baud(), hex(m.io.get(s.base+2,0)), s.tx_log.hex())
print({hex(a): hex(m.io[a]) for a in sorted(m.io) if 0x87200<=a<0x87220})
