import sys
sys.path.insert(0,'sub'); sys.path.insert(0,'work/sub')
import numpy as np
from ft5dsub.machine import Machine
from link import frame
m=Machine()
m.run(0.5)
def send(t,s,p=b'',wait=0.25):
    m.sci[0].rx(frame(t,s,p)); m.run(wait)
send(0xf0,1)
N=290
val=int(sys.argv[1],16)
zb=bytearray(N); zb[74:78]=bytes.fromhex('14452000'); zb[150:154]=bytes.fromhex('43300000')
z=bytes(zb)
send(0xf1,0,z); send(0xf1,0,z,0.6)
base=m.lcd.fb.copy()
for k in range(int(sys.argv[2]),int(sys.argv[3])):
    if 74<=k<78 or 150<=k<154: continue
    p=bytearray(z); p[k]=val
    send(0xf1,0,p); send(0xf1,0,p)
    d=m.lcd.fb!=base
    if d.any():
        ys,xs=np.nonzero(d)
        print(f"{k:3d} val={val:02x} changed {d.sum():6d} px bbox x {xs.min()}-{xs.max()} y {ys.min()}-{ys.max()}",flush=True)
        m.lcd.save(f"work/sub/map/{val:02x}_{k:03d}.png")
    else:
        print(f"{k:3d} val={val:02x} no change",flush=True)
    send(0xf1,0,z); send(0xf1,0,z)
    if (m.lcd.fb!=base).any(): print('  baseline not restored',flush=True); base=m.lcd.fb.copy()
