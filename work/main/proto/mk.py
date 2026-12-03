def frame(typ,b1,payload):
    ln=len(payload)+4
    h=bytes([typ,b1,ln>>8,ln&255]); hs=sum(h)&0xffff
    f=h+bytes([hs>>8,hs&255])+bytes(payload)
    cs=sum(f)&0xffff
    return f+bytes([cs>>8,cs&255])
def check(f):
    ln=(f[2]<<8)|f[3]
    assert len(f)==ln+4 and sum(f[:4])==(f[4]<<8|f[5]) and sum(f[:ln+2])&0xffff==(f[ln+2]<<8|f[ln+3])
A=bytes.fromhex('f002001e011001570000ffff3f003fff2010010000000000000000000000009905be')
check(A); print('A ok')
e3=frame(0xE3,0,[1,1,0,0,0,0,0,0]); check(e3); print('E3',e3.hex(' '),len(e3))
e0=frame(0xE0,0,[1,1,0, 0xF0,0x02, 0, 0,0,0,0]); check(e0); print('E0 idle',e0.hex(' '),len(e0))
e0=frame(0xE0,0,[1,1,0, 0xF0,0x03, 1, 0,160,0,60]); check(e0); print('E0 press F003 x=160 y=60',e0.hex(' '),len(e0))
p=bytearray(0x92); p[0x0c-6]=0;p[0x0d-6]=0; p[0x18-6]=0; p[0x19-6]=0xC9; p[0]=0;p[1]=1
fe=frame(0xFE,0,p); check(fe); print('FE nocard',len(fe)); print(fe.hex(' '))
