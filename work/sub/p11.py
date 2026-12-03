p='sub/ft5dsub/sdhi.py'
s=open(p).read()
s=s.replace('''        self._pumping = False
        self._sync()
''','''        self._pumping = False
''')
open(p,'w').write(s)
p='sub/ft5dsub/machine.py'
s=open(p).read()
s=s.replace('''        self.sdhi = SDHI(self)
''','''        self.sdhi = SDHI(self)
        self.sdhi._sync()
''')
open(p,'w').write(s)
