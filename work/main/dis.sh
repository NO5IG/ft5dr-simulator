#!/bin/sh
# dis.sh START END (hex): print disassembly lines with START <= addr < END
awk -v s="$1" -v e="$2" 'BEGIN{s=strtonum("0x" s); e=strtonum("0x" e)} /^ *[0-9a-f]+:\t/{a=$1; sub(":","",a); a=strtonum("0x" a); if(a>=s&&a<e) print}' /home/grahamc/ft5dr/work/dis/main.s
