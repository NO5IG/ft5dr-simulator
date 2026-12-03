p='sub/ft5dsub/machine.py'
s=open(p).read()
s=s.replace('''        self.exdmac_log.append((src, dst, words, size))
        del self.exdmac_log[:-100]''','''        self.exdmac_log.append((src, dst, words, size))
        del self.exdmac_log[:-100]
        self.exdmac_count += 1''')
s=s.replace('''        self.exdmac_log = []
''','''        self.exdmac_log = []
        self.exdmac_count = 0
''')
open(p,'w').write(s)
