import sys
sys.path.insert(0,'sub'); sys.path.insert(0,'work/sub')
from ft5dsub.machine import Machine
from ft5dsub.link import frame, vfo_payload
m=Machine(); m.run(0.4)
def send(t,s,p=b'',wait=0.25):
    m.sci[0].rx(frame(t,s,p)); m.run(wait)
send(0xf0,1)
k=int(sys.argv[1]); files=[]
for v in [int(x,16) for x in sys.argv[2:]]:
    p=vfo_payload(extra={k:v, 93:0x20, 90:0x10})
    send(0xf1,0,p); send(0xf1,0,p,0.4)
    f=f"work/sub/map/sw_{k:03d}_{v:02x}.png"; m.lcd.save(f); files.append(f)
print(' '.join(files))
