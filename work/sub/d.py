#!/usr/bin/env python3
"""dis.py ADDR [N]: print N disassembly lines starting at the first line >= ADDR (uses a line index)."""
import sys, os, bisect, pickle
S='work/dis/sub.s'; I='work/sub/sub.idx'
if not os.path.exists(I):
    addrs=[]; offs=[]; off=0
    with open(S,'rb') as f:
        for line in f:
            if line[:1]==b'f' and line[8:9]==b':':
                addrs.append(int(line[:8],16)); offs.append(off)
            off+=len(line)
    pickle.dump((addrs,offs),open(I,'wb'))
addrs,offs=pickle.load(open(I,'rb'))
a=int(sys.argv[1],16); n=int(sys.argv[2]) if len(sys.argv)>2 else 40
i=bisect.bisect_left(addrs,a)
with open(S,'rb') as f:
    f.seek(offs[i])
    for _ in range(n):
        l=f.readline().decode('latin1').rstrip()
        p=l.split('\t')
        print(p[0], '\t'.join(p[2:]) if len(p)>2 else l)
