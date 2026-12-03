p='/home/grahamc/ft5dr/main/h8sx/gen_core.py'
s=open(p).read()
old1='''new_rte = \'\'\'\\t  rd = GET_MEMORY_W (tmp);
\\t  tmp += 2;
\\t  h8_set_exr (cpu, (rd >> 8) & 0xff);
\\t  trace = (rd >> 15) & 1;
\\t  intMask = (rd >> 8) & 7;
\\t  rd = GET_MEMORY_L (tmp);'''
new1='''new_rte = \'\'\'\\t  if (INT_MODE2)
\\t    {
\\t      rd = GET_MEMORY_W (tmp);
\\t      tmp += 2;
\\t      h8_set_exr (cpu, (rd >> 8) & 0xff);
\\t      trace = (rd >> 15) & 1;
\\t      intMask = (rd >> 8) & 7;
\\t    }
\\t  rd = GET_MEMORY_L (tmp);'''
assert s.count(old1)==1
s=s.replace(old1,new1)
old2='''\\t  tmp -= 2;
\\t  SET_MEMORY_W (tmp, ((trace << 7) | intMask) << 8);
\\t  h8_set_reg (cpu, SP_REGNUM, tmp);'''
new2='''\\t  if (INT_MODE2)
\\t    {
\\t      tmp -= 2;
\\t      SET_MEMORY_W (tmp, ((trace << 7) | intMask) << 8);
\\t    }
\\t  h8_set_reg (cpu, SP_REGNUM, tmp);'''
assert s.count(old2)==1
s=s.replace(old2,new2)
old3='''# --- second pass: use the real H8SX (advanced mode, interrupt mode 2) exception
# stack frame -- EXR word, then CCR:PC long -- instead of upstream's 3-long frame.'''
new3='''# --- second pass: use the real H8SX (advanced mode) exception stack frame --
# CCR:PC long, with the EXR word below it in interrupt control mode 2
# (INTCR.INTM = 10) -- instead of upstream's 3-long frame.'''
assert s.count(old3)==1
s=s.replace(old3,new3)
open(p,'w').write(s)
p='/home/grahamc/ft5dr/main/h8sx/shim.h'
s=open(p).read()
old='''static inline unsigned mem_r'''
s=s.replace(old,'''/* interrupt control mode 2 selected in INTCR (FFFF32): EXR is part of the exception frame */
#define INT_MODE2 ((h8_mem[0xffff32] & 0x30) == 0x20)

'''+old,1)
open(p,'w').write(s)
