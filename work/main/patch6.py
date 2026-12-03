p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''EXTAL = 12_000_000         # crystal; the on-chip USB needs 12 MHz x 4 = 48 MHz (inferred)
PCLK = 2 * EXTAL           # SCKCR = 0x0111: system, peripheral and bus clocks all EXTAL x 2
IPS = 12_000_000           # virtual instructions per second (taking 2 clock states per instruction)''',
'''PCLK = 16_000_000          # peripheral clock: the COM-port BRR table at 0x470B6 (0x67 0x33 0x19 0x0C for
                           # 4800/9600/19200/38400) only fits 16 MHz.  SCKCR = 0x0111 makes the system
                           # clock the same, so the crystal is presumably 8 MHz (x2).
IPS = 8_000_000            # virtual instructions per second (taking 2 clock states per instruction)''')
open(p,'w').write(s)
p='/home/grahamc/ft5dr/main/run_main.py'
s=open(p).read()
rep('''for n, s in m.sci.items():
    def tx(b, n=n):
        print(f"[t={m.now:9.5f}] sci{n} tx {b:02x}")
    s.on_tx = tx
''','''class TxPrinter:
    """Print what a serial channel sends, one line per burst."""

    def __init__(self, n):
        self.n, self.buf, self.t0, self.last = n, bytearray(), 0.0, 0.0

    def __call__(self, b):
        if self.buf and m.now - self.last > 4 * m.sci[self.n].byte_time():
            self.flush()
        if not self.buf:
            self.t0 = m.now
        self.buf.append(b)
        self.last = m.now

    def flush(self):
        if self.buf:
            print(f"[t={self.t0:9.5f}] sci{self.n} tx[{len(self.buf)}] {self.buf.hex(' ')}")
            self.buf = bytearray()


for n, s in m.sci.items():
    s.on_tx = TxPrinter(n)
''')
rep('''print("hot reads: "''','''for s in m.sci.values():
    s.on_tx.flush()
print("hot reads: "''')
open(p,'w').write(s)
