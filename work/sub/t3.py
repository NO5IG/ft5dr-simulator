import sys
sys.path.insert(0,'sub'); sys.path.insert(0,'work/sub')
from ft5dsub.machine import Machine
from link import frame
m=Machine()
tx=bytearray()
m.sci[0].on_tx=tx.append
m.run(0.5)
def send(t,s,p=b'',wait=0.3):
    global tx
    del tx[:]
    m.sci[0].rx(frame(t,s,p)); m.run(wait)
    print(f"sent {t:02x}/{s:02x} len {len(p)} -> tx {bytes(tx).hex()}  mode={m.cpu.peek(0x8a8d,1).hex()} st={m.cpu.peek(0x1d194,1).hex()} lcd frames={m.lcd.frames} on={m.lcd.display_on}")
if __name__=='__main__':
    send(0xf0,1)
    pay=eval(sys.argv[2])
    t,s=[int(x,16) for x in sys.argv[1].split('/')]
    send(t,s,pay); send(t,s,pay)
    m.lcd.save(sys.argv[3], scale=2)
