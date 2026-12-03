import sys
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
from ft5dsub.link import MainStub, describe
m=Machine()
s=MainStub(m, verbose=True)
m.run(1.0)
m.touch(100,60); m.run(0.3); m.touch(200,200); m.run(0.2); m.release(); m.run(0.3)
s.extra={1:0x40}; m.run(0.5)
print(len(s.events), s.rx.errors, m.sci[0].tx_log[:40].hex())
m.lcd.save('work/sub/s4.png')
