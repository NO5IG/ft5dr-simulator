import sys, collections
sys.path.insert(0,'/home/grahamc/ft5dr/main/h8sx')
from h8sx import *
img=open('/home/grahamc/ft5dr/ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin','rb').read()
seen={}
cnt=collections.Counter()
io={}
def rd(a,s):
    v=0
    for i in range(s): v=(v<<8)|cpu.mem[a+i]
    cnt[('R',a)]+=1
    if ('R',a) not in seen:
        seen[('R',a)]=1; print(f"R{s} {a:06x} -> {v:x} pc={cpu.pc:06x}")
    return v
def wr(a,s,v):
    cnt[('W',a)]+=1
    if ('W',a) not in seen:
        seen[('W',a)]=1; print(f"W{s} {a:06x} <- {v:x} pc={cpu.pc:06x}")
    for i in range(s): cpu.mem[a+i]=(v>>(8*(s-1-i)))&0xff
cpu=H8SX(rd,wr)
cpu.load(0,img)
cpu.hook(0xFFEA00,0x1000000)
cpu.reset()
N=int(sys.argv[1]) if len(sys.argv)>1 else 2000000
done=0
pcs=collections.Counter()
while done<N:
    n=cpu.run(10000); done+=n
    pcs[cpu.pc]+=1
    if n<10000:
        print("halt",cpu.halt_info(),cpu.dump()); break
print(cpu.dump())
print(pcs.most_common(8))
print([(k[0],hex(k[1]),v) for k,v in cnt.most_common(12)])
