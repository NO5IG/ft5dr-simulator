import sys
sys.path.insert(0,'sub'); sys.path.insert(0,'work/sub')
from t3 import *
send(0xf0,1)
z=bytearray(290)
send(0xf1,0,z); send(0xf1,0,z)
print('zero290 frames',m.lcd.frames)
for k in range(0,12):
    p=bytearray(290); p[k]=0x31
    f0=m.lcd.frames
    send(0xf1,0,p,0.15)
    print(k,'frames',m.lcd.frames-f0, m.cpu.peek(0x8e47,16).hex(), m.cpu.peek(0x8a8f,1).hex(), m.cpu.peek(0x8f77,1).hex(),m.cpu.peek(0x8d7b,1).hex())
