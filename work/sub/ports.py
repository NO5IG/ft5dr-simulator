import re,collections
prev=None
out=collections.defaultdict(list)
with open('work/dis/sub.s',errors='replace') as f:
    for line in f:
        p=line.rstrip('\n').split('\t')
        if len(p)<4: prev=None; continue
        ins=p[2]+' '+p[3]
        if prev:
            m=re.match(r'(bset|bclr|btst)\s+#(\d), \[r(\d+)\]\.b',ins)
            if m and m.group(3)==prev[1]:
                out[(prev[0],m.group(2),m.group(1))].append(p[0].strip(':'))
        m=re.match(r'mov.l\s+#0x(8c0[0-9a-f]{2}), r(\d+)',ins)
        prev=(m.group(1),m.group(2)) if m else None
for k in sorted(out):
    print(k, ' '.join(out[k][:12]))
