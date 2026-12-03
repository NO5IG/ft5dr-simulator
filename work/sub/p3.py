p='sub/rx/rxmem.c'
s=open(p).read()
old='''#define IS_IO(a) ((unsigned) (a) - 0x80000u < 0x80000u && rx_io_hook[(unsigned) (a) - 0x80000u] && ++rx_io_count)'''
new='''/* A second hooked range [rx_ext_lo, rx_ext_hi) for a device on the external bus (FT5DR: the LCD
   controller in the CS2 area).  Empty by default.  */
unsigned rx_ext_lo = 1, rx_ext_hi = 0;
#define IS_IO(a) (((unsigned) (a) - 0x80000u < 0x80000u && rx_io_hook[(unsigned) (a) - 0x80000u] && ++rx_io_count) \\
                  || ((unsigned) (a) >= rx_ext_lo && (unsigned) (a) < rx_ext_hi && ++rx_io_count))'''
assert old in s
s=s.replace(old,new)
open(p,'w').write(s)
p='sub/rx/rx.py'
s=open(p).read()
old='''    def watch(self, lo, hi=None):'''
new='''    def hook_ext(self, lo, hi):
        """Also route accesses in [lo, hi) (anywhere in the address space) to the callbacks."""
        ctypes.c_uint.in_dll(self.lib, "rx_ext_lo").value = lo
        ctypes.c_uint.in_dll(self.lib, "rx_ext_hi").value = hi

    def watch(self, lo, hi=None):'''
assert old in s
s=s.replace(old,new)
open(p,'w').write(s)
