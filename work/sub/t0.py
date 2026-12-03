import sys, collections
sys.path.insert(0,'sub/rx')
from rx import RX, PC
io={}
seen={}
order=[]
def rd(a,n):
    v=0
    for i in range(n): v|=io.get(a+i,0)<<(8*i)
    if a==0x8003c:
        g=io.get
        v=((~g(0x80032, 1) & 1) | ((~g(0x80033, 1) & 1) << 1) | ((~g(0x8002A, 1) & 1) << 2)| ((~g(0x80036, 0) & 1) << 3) | ((~g(0x80035, 1) & 1) << 4))
    k=('R',a)
    if k not in seen: seen[k]=1; print(f"R{n} {a:06x} -> {v:x} pc={cpu.pc:08x}")
    cnt[a]+=1
    return v
def wr(a,n,v):
    k=('W',a)
    if k not in seen: seen[k]=1; print(f"W{n} {a:06x} <- {v:x} pc={cpu.pc:08x}")
    for i in range(n): io[a+i]=(v>>(8*i))&0xff
cnt=collections.Counter()
cpu=RX(rd,wr)
fw=open('ft5dr-firmware/firmware/FT5D_SUB_v1.10.bin','rb').read()
cpu.load(0xffc00000,fw)
cpu.hook(0x80000,0x100000)
cpu.reset()
N=int(sys.argv[1]) if len(sys.argv)>1 else 2000000
for i in range(N//100000):
    cpu.run(100000)
    if cpu.last_result!=1: print("stop",hex(cpu.last_result)); break
print(cpu.dump())
print(cnt.most_common(8))
