import sys
sys.path.insert(0,'/home/grahamc/ft5dr/main')
from ft5dmain.machine import Machine
m=Machine(nvram=b'')
fr=[]
m.sci[6].on_tx=lambda b: fr.append((m.now,b))
m.sci[1].on_tx=lambda b: fr.append((m.now,0x1000|b))
m.run(1); m.power_key(True); m.run(1.5); m.power_key(False); m.run(40)
print("after 40s", m.cpu.dump(), m.sleeping, m.stopped, len(fr), "bytes; last tx at", fr[-1][0] if fr else None)
n=len(fr)
m.power_key(True); m.run(3); m.power_key(False); m.run(3)
print("after power key 3s", m.cpu.dump(), "sleeping",m.sleeping, "ee[fffe]=%02x"%m.nvram[0xfffe], "new bytes", len(fr)-n)
print(bytes(b&0xff for t,b in fr[n:n+80]).hex(' '))
print({k:v for k,v in m.irq_counts.items()})
m.power_key(True); m.run(1.5); m.power_key(False); m.run(5)
print("after power on again", m.cpu.dump(), "sleeping",m.sleeping, "ee[fffe]=%02x"%m.nvram[0xfffe], "bytes", len(fr)-n)
