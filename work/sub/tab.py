import struct,sys
fw=open('ft5dr-firmware/firmware/FT5D_SUB_v1.10.bin','rb').read()
a=int(sys.argv[1],16); n=int(sys.argv[2])
print([hex(x) for x in struct.unpack('<%dI'%n, fw[a-0xffc00000:a-0xffc00000+4*n])])
