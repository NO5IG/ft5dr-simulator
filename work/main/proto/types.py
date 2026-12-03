import re
L=open('/home/grahamc/ft5dr/work/dis/main.s').read().split('\n')
out={}
for i,l in enumerate(L):
    m=re.search(r'mov\.w\t(r4|e4|e3),@0xff3d74:32',l)
    if not m: continue
    addr=l.split(':')[0].strip()
    typ=tot=ln=None
    for j in range(i-1,i-8,-1):
        mm=re.search(r'mov\.w\t#(0x[0-9a-f]+),(r4|e4)',L[j])
        if mm:
            if typ is None: typ=mm.group(1)
            elif tot is None: tot=mm.group(1)
    for j in range(i+1,i+6):
        mm=re.search(r'mov\.w\t#(0x[0-9a-f]+),r4',L[j])
        if mm: ln=mm.group(1);break
    out.setdefault(typ,[]).append((addr,tot,ln))
for k in sorted(out,key=lambda x:str(x)):
    print(k,' '.join('%s(tot=%s,len=%s)'%a for a in out[k]))
