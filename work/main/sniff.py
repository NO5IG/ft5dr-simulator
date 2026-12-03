import sys, collections
sys.path.insert(0,'/home/grahamc/ft5dr/main')
from ft5dmain.machine import Machine, PORTS
m=Machine(nvram='/home/grahamc/ft5dr/main/nvram.bin')
pcs={n:collections.Counter() for n in PORTS}
log={n:[] for n in PORTS}
for name in sys.argv[2:]:
    def cb(old,new,name=name):
        pc=m.cpu.pc
        pcs[name][pc]+=1
        if len(log[name])<400000: log[name].append((m.now,pc,old,new,m.io[PORTS[name][2]]))
    m.on_port(name,cb)
m.run(1.0); m.power_key(True); m.run(1.5); m.power_key(False); m.run(float(sys.argv[1]))
import pickle
pickle.dump(log,open('/home/grahamc/ft5dr/work/main/portlog.pkl','wb'))
for name in sys.argv[2:]:
    print(name, len(log[name]), [(hex(k),v) for k,v in pcs[name].most_common(12)])
