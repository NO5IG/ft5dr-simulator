import sys,time,cProfile,pstats
sys.path.insert(0,'sub'); sys.path.insert(0,'work/sub')
from ft5dsub.machine import Machine, IPS
m=Machine()
m.run(0.5)
m.read_counts.clear(); m.irq_counts.clear()
t=time.time()
cProfile.run('m.run(1.0)','work/sub/prof.out')
dt=time.time()-t
print('1s virtual in',dt,'->',IPS/dt/1e6,'Mips')
print(m.read_counts.most_common(6), dict(m.irq_counts))
pstats.Stats('work/sub/prof.out').sort_stats('tottime').print_stats(12)
