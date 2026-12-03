import struct, pefile, sys, datetime
from unicorn import *
from unicorn.x86_const import *

EXE=sys.argv[1]; RES=sys.argv[2]; OUT=sys.argv[3]; DATLEN=int(sys.argv[4],0)
pe=pefile.PE(EXE); IB=pe.OPTIONAL_HEADER.ImageBase
res=open(RES,"rb").read()
time_val=struct.unpack_from("<I",res,0)[0]
enc=res[4:4+DATLEN]
print(f"timestamp raw={time_val:#x}  utc={datetime.datetime.utcfromtimestamp(time_val)}  enc_len={len(enc)}")

def emu_decrypt(keystr):
    uc=Uc(UC_ARCH_X86,UC_MODE_32)
    # map image
    size=pe.OPTIONAL_HEADER.SizeOfImage
    base=IB
    msize=(size+0xfff)&~0xfff
    uc.mem_map(base,msize)
    uc.mem_write(base, pe.get_memory_mapped_image(ImageBase=IB))
    # stub security check FUN_0040a6eb -> ret
    uc.mem_write(0x40a6eb, b"\xc3")
    # scratch region
    SCR=0x20000000; uc.mem_map(SCR,0x400000)
    ctx=SCR            # this/DES context
    keyb=SCR+0x100000  # key string
    inp =SCR+0x110000  # too small; put input elsewhere
    uc.mem_write(keyb, keystr.encode()+b"\x00")
    IN=0x30000000; OUTB=0x40000000; CNT=SCR+0x200000
    uc.mem_map(IN,(len(enc)+0xfff)&~0xfff)
    uc.mem_map(OUTB,(len(enc)+0xfff)&~0xfff)
    uc.mem_write(IN, enc)
    # stack
    ST=0x50000000; uc.mem_map(ST,0x100000); esp=ST+0x80000
    def call(addr,this,args):
        sp=esp
        for a in reversed(args):
            sp-=4; uc.mem_write(sp,struct.pack("<I",a))
        sp-=4; uc.mem_write(sp,struct.pack("<I",0xdeadd00d)) # ret addr
        uc.reg_write(UC_X86_REG_ECX,this)
        uc.reg_write(UC_X86_REG_ESP,sp)
        uc.emu_start(addr,0xdeadd00d)
    # keyschedule FUN_004082c0(this, keyptr)
    call(0x4082c0, ctx, [keyb])
    # decrypt FUN_00408350(this, in, len, out, len, &cnt)
    call(0x408350, ctx, [IN, len(enc), OUTB, len(enc), CNT])
    out=uc.mem_read(OUTB, len(enc))
    n=struct.unpack("<I",uc.mem_read(CNT,4))[0]
    return bytes(out), n

# candidate key strings
cands={}
cands["utc"]=datetime.datetime.utcfromtimestamp(time_val).strftime("%Y%m%d%H%M%S")
for tzname,off in [("gmt",0),("jst",9),("est-5",-5),("pst-8",-8)]:
    cands[tzname]=datetime.datetime.utcfromtimestamp(time_val+off*3600).strftime("%Y%m%d%H%M%S")
import collections,math
def score(d):
    import re
    return sum(len(x) for x in re.findall(rb"[\x20-\x7e]{5,}", d)), d.count(0)
import os
if os.environ.get("KEYONLY"):
    cands={k:v for k,v in cands.items() if k==os.environ["KEYONLY"]}
best=None
for name,ks in cands.items():
    try:
        out,n=emu_decrypt(ks)
    except Exception as e:
        print(f"  key[{name}]={ks}: EMU ERROR {e}"); continue
    pr,z=score(out)
    print(f"  key[{name}]={ks}: n={n} printable={pr} zeros={z} head={out[:16].hex()}")
    if best is None or pr>best[0]:
        best=(pr,name,ks,out)
if best:
    pr,name,ks,out=best
    open(OUT,"wb").write(out)
    print(f"\nBEST key[{name}]={ks} -> wrote {OUT} ({len(out)} bytes)")
