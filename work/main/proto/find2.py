import struct
fw=open('/home/grahamc/ft5dr/ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin','rb').read()
for i in range(0,len(fw)-4,2):
    v=struct.unpack('>I',fw[i:i+4])[0]
    if 0x14b80<=v<=0x14cc4: print('%06x -> %06x'%(i,v))
