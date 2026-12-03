p='sub/README.md'
s=open(p).read()
a='reaches its idle state in about 60 ms of virtual time:'
assert a in s
s=s.replace(a,'reaches its idle state in about 0.21 s of virtual time\n  (LCD sleep-out sent; a 20 s run stays there with no stop):')
a='''* No missing or wrong instructions were met. The firmware uses `utof`, `ftou`, `fdiv`, `itof`
  and string instructions (`smovf`) in the paths exercised.'''
assert a in s
s=s.replace(a,'''* No unimplemented instruction stopped the core in any run. Wrong results would not be noticed
  unless they showed on screen; the firmware contains float instructions (`utof`, `ftou`, `fdiv`)
  whose paths were not checked.''')
a='''* Speed: 24 to 29 M instructions per real second on the development machine;'''
assert a in s
s=s.replace(a,'''* Speed: 24 to 29 M instructions per real second on an otherwise idle development machine
  (8 M when it was loaded);''')
open(p,'w').write(s)
