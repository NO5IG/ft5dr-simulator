import pickle,sys
log=pickle.load(open('/home/grahamc/ft5dr/work/main/portlog.pkl','rb'))
def dec(name,clk,dat,rising=True,limit=80):
    bits=[];out=[];t0=None;pc0=None
    for t,pc,old,new,ddr in log[name]:
        ch=old^new
        other=ch&~((1<<clk)|(1<<dat))
        if other:
            if bits:
                out.append((t0,pc0,''.join(map(str,bits)))); bits=[]
            out.append((t,pc,f"-- bits {other:02x} -> {new&other:02x}  (DR={new:02x} DDR={ddr:02x})"))
        if ch>>clk&1 and (new>>clk&1)==(1 if rising else 0):
            if not bits: t0,pc0=t,pc
            bits.append(new>>dat&1)
    if bits: out.append((t0,pc0,''.join(map(str,bits))))
    for t,pc,sx in out[:limit]:
        if sx[0] in '01':
            v=int(sx,2); print(f"{t:8.4f} {pc:06x} {name} [{len(sx):3d}] {v:0{(len(sx)+3)//4}x}")
        else: print(f"{t:8.4f} {pc:06x} {name} {sx}")
    print(len(out),'events')
name=sys.argv[1]; dec(name,int(sys.argv[2]),int(sys.argv[3]),limit=int(sys.argv[4]))
