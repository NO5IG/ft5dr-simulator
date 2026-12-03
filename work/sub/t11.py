import sys
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
from ft5dsub.link import MainStub, describe
from ft5dsub.sdhi import SDCard
m=Machine(); s=MainStub(m); s.extra[1]=2
img=bytearray(open('work/sub/sd.img','rb').read())
m.after(0.2, m.sdhi.insert, SDCard(img))
gps=bytearray(); m.sci[2].on_tx=gps.append
m.run(3)
print('gps tx:',bytes(gps))
print('main tx head:',m.sci[0].tx_log[:60].hex())
print([ (round(t,3),hex(a),hex(b),len(c)) for t,a,b,c in s.events], s.rx.errors)
open('work/sub/sd_after.img','wb').write(img)
print('P1 P2 P7 P8 latches', [hex(m.io.get(0x8c020+n,0)) for n in (1,2,7,8)])
