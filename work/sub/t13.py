import sys,time
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
from ft5dsub.link import MainStub
m=Machine(); s=MainStub(m)
for i in range(10):
    t=time.time(); m.run(1); print(i, round(time.time()-t,2), len(m._events), end=' | ')
