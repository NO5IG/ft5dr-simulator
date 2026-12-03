import sys
sys.path.insert(0,'sub'); sys.path.insert(0,'work/sub')
from ft5dsub.machine import Machine
from link import frame
m=Machine()
tx=bytearray(); m.sci[0].on_tx=tx.append
m.run(0.5)
def send(t,s,p=b'',wait=0.3):
    m.sci[0].rx(frame(t,s,p)); m.run(wait)
send(0xf0,1)
p=bytearray(290)
for kv in sys.argv[2:]:
    k,v=kv.split('=')
    v=bytes.fromhex(v); p[int(k):int(k)+len(v)]=v
send(0xf1,0,p); send(0xf1,0,p,0.6)
m.lcd.save(sys.argv[1])
print('tx',tx.hex())
