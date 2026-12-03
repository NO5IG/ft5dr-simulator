import sys, collections
sys.path.insert(0,'/home/grahamc/ft5dr/main')
from ft5dmain import machine as M
m=M.Machine(nvram='/home/grahamc/ft5dr/main/nvram.bin')
pcs=collections.defaultdict(collections.Counter)
orig=m._rb
watch={v[0]:k for k,v in M.PORTS.items()}
def rb(a):
    if a in watch: pcs[watch[a]][m.cpu.pc]+=1
    return orig(a)
m._rb=rb
m.run(1.0); m.power_key(True); m.run(1.5); m.power_key(False); m.run(6)
for k,c in sorted(pcs.items()):
    print(k,[(hex(p),n) for p,n in c.most_common(14)])
