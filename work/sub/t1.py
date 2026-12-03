import sys
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
m=Machine()
m.run(float(sys.argv[1]) if len(sys.argv)>1 else 1)
print(len(m.lcd_log))
for e in m.lcd_log[:200]: print(e[0], 'DAT' if e[1] else 'CMD', e[2], hex(e[3]), hex(e[4]))
for a in (0x8a85,0x1054a,0x12615,0x1d194,0x688d8): print(hex(a), m.cpu.peek(a,4).hex())
print('ports', {hex(a): hex(m.io[a]) for a in sorted(m.io) if 0x8c000<=a<0x8c040})
