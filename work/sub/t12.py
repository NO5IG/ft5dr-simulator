import sys
sys.path.insert(0,'sub')
from ft5dsub.machine import Machine
m=Machine()
t=None
while m.now<1 and not (m.lcd.log and m.lcd.log[-1][0]==0x11): m.step(20000)
print('sleep-out at',m.now)
