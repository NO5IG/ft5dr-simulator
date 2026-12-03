p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''            return PCLK / (8 * (4 ** (self.r[0] & 3)) * (self.r[1] + 1))
        div = 32''','''            return PCLK / (4 * (4 ** (self.r[0] & 3)) * (self.r[1] + 1))
        div = 32''')
rep('''        if not self.sleeping:
            flags = cpu.step(n)''','''        # Stop at the next device deadline, so that e.g. DMAC-fed serial bytes
        # follow one another at the baud rate and not at the step size.
        if self._due < INF:
            k = int((self._due - self.insns / IPS) * IPS) + 1
            if k < n:
                n = max(k, 16)
        if not self.sleeping:
            flags = cpu.step(n)''')
open(p,'w').write(s)
