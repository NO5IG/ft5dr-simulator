import sys,struct
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
from ft5dsub.link import MainStub, describe
m=Machine()
s=MainStub(m, verbose=True)
m.run(1.0)
log=[]
orig=m._adc_default
def src(u,ch):
    v=orig(u,ch)
    if u==1 and ch in(18,19): log.append((round(m.now,4),ch,v,hex(m.io.get(0x8c025,0)),hex(m.io.get(0x8c028,0))))
    return v
m.adc_source=src
m.touch(100,60); m.run(0.08)
for l in log: print(l)
print(struct.unpack('<8H',m.cpu.peek(0x1294e,16)), struct.unpack('<2H',m.cpu.peek(0x1295e,4)))
print(m.sci[0].tx_log.hex())
