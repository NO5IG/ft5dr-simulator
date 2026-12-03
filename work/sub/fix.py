p='work/sub/t0.py'
s=open(p).read()
s=s.replace("    if a==0x8003c: v=0x1f\n","    if a==0x8003c:\n        g=io.get\n        v=((~g(0x80032, 1) & 1) | ((~g(0x80033, 1) & 1) << 1) | ((~g(0x8002A, 1) & 1) << 2)| ((~g(0x80036, 0) & 1) << 3) | ((~g(0x80035, 1) & 1) << 4))\n")
open(p,'w').write(s)
