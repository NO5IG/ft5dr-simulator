p='sub/rx/rxmem.c'
s=open(p).read()
old=s[s.index('#define IS_IO(a)'):s.index('void init_mem')]
new='''/* rx_io_hook flags: bit 0 = reads call back, bit 1 = writes call back.  A register hooked for
   writes only is read straight from memory, which the machine model keeps up to date (rx_poke);
   that keeps status registers the firmware polls in tight loops out of the callback path.  */
#define IS_IO(a, bit) (((unsigned) (a) - 0x80000u < 0x80000u && (rx_io_hook[(unsigned) (a) - 0x80000u] & (bit)) && ++rx_io_count) \\
                       || ((unsigned) (a) >= rx_ext_lo && (unsigned) (a) < rx_ext_hi && ++rx_io_count))

'''
s=s.replace(old,new)
s=s.replace('''  if (IS_IO (a))
    return rx_io_read (a, n);''','''  if (IS_IO (a, 1))
    return rx_io_read (a, n);''')
s=s.replace('''  if (IS_IO (a))
    { rx_io_write (a, n, v); return; }''','''  if (IS_IO (a, 2))
    { rx_io_write (a, n, v); return; }''')
open(p,'w').write(s)
p='sub/rx/rxapi.c'
s=open(p).read()
s=s.replace('''    if (a - 0x80000u < 0x80000u) rx_io_hook[a - 0x80000u] = on;''','''    if (a - 0x80000u < 0x80000u) rx_io_hook[a - 0x80000u] = on == 1 ? 3 : on;   /* 1 = both, 2 = writes only, 0 = none */''')
s=s.replace('''void rx_peek (''','''/* Store bytes without touching the decode cache state (for data, not code).  */
void rx_poke (unsigned addr, const unsigned char *data, int n) { mem_put_blk (addr, (void *) data, n); }
void rx_peek (''')
open(p,'w').write(s)
p='sub/rx/rx.py'
s=open(p).read()
s=s.replace('''    def hook(self, lo, hi=None, on=True):
        """Route accesses in [lo, hi) of the I/O area 0x80000-0xFFFFF to the callbacks."""''','''    def poke(self, addr, data):
        """Write data bytes to memory (no callbacks)."""
        data = bytes(data)
        self.lib.rx_poke(ctypes.c_uint(addr), data, len(data))

    def hook(self, lo, hi=None, on=True):
        """Route accesses in [lo, hi) of the I/O area 0x80000-0xFFFFF to the callbacks.
        on=2 hooks writes only: reads then come straight from memory (see poke)."""''')
open(p,'w').write(s)
