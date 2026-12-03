p='sub/ft5dsub/link.py'
s=open(p).read()
s=s.replace("vfo_payload(self.a_hz, self.b_hz, self.extra)","vfo_payload(self.a_hz, self.b_hz, extra=self.extra)")
open(p,'w').write(s)
