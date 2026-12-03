import sys
sys.path.insert(0,'/home/grahamc/ft5dr/main')
from ft5dmain.machine import Machine
from ft5dmain.board import Board
def frame(typ, sub, payload):
    ln=len(payload)+4
    h=[typ,sub,ln>>8,ln&255]; hs=sum(h); f=h+[hs>>8,hs&255]+list(payload); s=sum(f); return bytes(f+[s>>8,s&255])
E3=frame(0xE3,0,[1,1,0,0,0,0,0,0])
fe=[0,1]+[0]*16+[0,0xC9]+[0]*126
FE=frame(0xFE,0,fe)
print(E3.hex(' '), len(FE), FE[-2:].hex())
m=Machine(nvram=b''); b=Board(m)
buf=bytearray(); frames=[]
def tx(x):
    buf.append(x)
m.sci[6].on_tx=tx
m.run(1); m.power_key(True); m.run(1.5); m.power_key(False)
sent=False
for i in range(1500):
    m.run(0.01)
    if buf and not sent and len(buf)>=40:
        m.sci[6].feed(E3); m.sci[6].feed(FE); sent=True; t=m.now
print("fed at",t,"ver valid",m.cpu.mem[0xff813e],bytes(m.cpu.mem[0xff813f:0xff8142]).hex(),"parse err idx",bytes(m.cpu.mem[0xffbac6:0xffbac8]).hex(),"SD state",hex(m.cpu.mem[0xffba4e]),"bab1",hex(m.cpu.mem[0xffbab1]))
print("tx bytes",len(buf)); 
i=0
while i<len(buf):
    if buf[i]==0: i+=1; continue
    ln=(buf[i+2]<<8)|buf[i+3]; print(f"  frame {buf[i]:02x}{buf[i+1]:02x} len {ln} byte7={buf[i+7]:02x}"); i+=ln+4
# key press test: each PORTD key
for k in ("PD0","PD1","PD2","PD3","PD4","PD5","PD6","PF7"):
    n=len(buf); b.key(k,True); m.run(0.3); b.key(k,False); m.run(0.5)
    new=buf[n:]
    print(k, "->", " ".join(f"{new[j]:02x}{new[j+1]:02x}" for j in range(len(new)-1) if new[j]>=0xf0 and (j==0 or new[j-1]==0) and new[j+2]==0)[:80], "mode", hex(m.cpu.mem[0xffa9f3]))
