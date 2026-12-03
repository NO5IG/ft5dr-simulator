import struct,collections
fw=open('ft5dr-firmware/firmware/FT5D_SUB_v1.10.bin','rb').read()
B=0xffc00000
intb=0xfff2d89c
v=struct.unpack('<256I',fw[intb-B:intb-B+1024])
c=collections.Counter(v)
for i,a in enumerate(v):
    if c[a]<5: print(i,hex(a))
print([ (hex(a),n) for a,n in c.items() if n>=5])
print('fixed',[hex(x) for x in struct.unpack('<32I',fw[-128:])])
