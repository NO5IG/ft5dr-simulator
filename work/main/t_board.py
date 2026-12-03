import sys
sys.path.insert(0,'/home/grahamc/ft5dr/main')
from ft5dmain.machine import Machine, IPS
from ft5dmain.board import Board
m=Machine(nvram=b''); b=Board(m)
m.run(1); m.power_key(True); m.run(1.5); m.power_key(False); m.run(10)
print("IPS",IPS,"pc",hex(m.cpu.pc),"stopped",m.stopped)
print("dac",{k:hex(v) for k,v in sorted(b.dac.items())})
print("latch",{k:(n,hex(v)) for k,(n,v) in b.latch.items()})
print("pll",{k:[hex(x) for x in list(v)[-8:]] for k,v in b.pll.items()})
print("rtc",[(hex(c),d.hex()) for c,d in b.rtc.log[:6]], "ram time", bytes(m.cpu.mem[0xffa9ca:0xffa9d0]).hex())
print("codec",len(b.codec_writes()), "power_hold",b.power_hold)
