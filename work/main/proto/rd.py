import sys,struct
fw=open('/home/grahamc/ft5dr/ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin','rb').read()
cmd=sys.argv[1]
if cmd=='hex':
    a=int(sys.argv[2],16);n=int(sys.argv[3],0)
    for i in range(0,n,16):
        b=fw[a+i:a+i+16]
        print('%06x: %s  %s'%(a+i,b.hex(' '),''.join(chr(c) if 32<=c<127 else '.' for c in b)))
elif cmd=='tbl':
    a=int(sys.argv[2],16);n=int(sys.argv[3],0);s=int(sys.argv[4],0) if len(sys.argv)>4 else 0
    for i in range(s,s+n):
        print('%02x: %06x'%(i,struct.unpack('>I',fw[a+4*i:a+4*i+4])[0]))
if cmd=='touch':
    a=int(sys.argv[2],16)
    n=struct.unpack('>H',fw[a:a+2])[0]; print('count',n)
    for i in range(n):
        print(struct.unpack('>HHHHh',fw[a+2+10*i:a+12+10*i]))
