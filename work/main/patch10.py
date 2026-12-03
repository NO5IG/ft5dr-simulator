p='/home/grahamc/ft5dr/main/h8sx/api.inc'
s=open(p).read()
def rep(old,new,cnt=1):
    global s
    assert s.count(old)==cnt,(old,s.count(old))
    s=s.replace(old,new)
rep('''  int active, tx, bit, acked, n;''','''  int active, tx, turn, bit, acked, n;''')
rep('''        { i->active = 1; i->tx = 0; i->bit = 0; i->n = 0; }''','''        { i->active = 1; i->tx = i->turn = 0; i->bit = 0; i->n = 0; }''')
rep('''              else { i->out = 0; i->tx = r == 2 ? 2 : 0; }     /* acknowledge */''','''              else { i->out = 0; i->turn = r == 2; }           /* acknowledge */''')
rep('''              if (i->tx == 2) { i->tx = 1; i->data = i->next (); i->out = (i->data >> 7) & 1; }
            }
        }
      else if (i->tx == 2)                          /* falling after the 8th bit of a read address */
        ;
''','''              if (i->turn) { i->tx = 1; i->data = i->next (); i->out = (i->data >> 7) & 1; }
            }
        }
''')
open(p,'w').write(s)
