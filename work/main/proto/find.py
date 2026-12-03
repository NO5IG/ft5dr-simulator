import sys,struct
fw=open('/home/grahamc/ft5dr/ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin','rb').read()
for v in sys.argv[1:]:
    p=struct.pack('>I',int(v,16)); i=-1
    while True:
        i=fw.find(p,i+1)
        if i<0: break
        if i%2==0: print(v,'at %06x'%i)
