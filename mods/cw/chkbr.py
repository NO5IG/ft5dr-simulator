#!/usr/bin/env python3
"""Check an objdump -d listing of the mod: every branch must land on a label.

The H8 assembler does not diagnose an 8-bit branch whose target is out of range; it truncates
the displacement.  Every branch in cw.S goes to a label, so a branch into the middle of nowhere
is a truncated one.  Usage: h8300-elf-objdump -d cw.elf | chkbr.py
"""
import re
import sys

labels, branches, insns = set(), [], set()
for line in sys.stdin:
    m = re.match(r"^([0-9a-f]+) <(.+)>:", line)
    if m:
        labels.add(int(m.group(1), 16))
        continue
    m = re.match(r"^\s*([0-9a-f]+):\t[0-9a-f ]+\t(\S+)\t(.*)", line)
    if m:
        insns.add(int(m.group(1), 16))
        t = re.search(r"\(0x([0-9a-f]+)\)", m.group(3))
        if t and (m.group(2).startswith("b") and m.group(2) not in ("bset", "bclr", "bnot", "btst", "bld", "bst", "bist", "bild")):
            branches.append((int(m.group(1), 16), m.group(2), int(t.group(1), 16)))
bad = [(a, op, t) for a, op, t in branches if t not in labels]
for a, op, t in bad:
    print(f"chkbr: {a:#x}: {op} goes to {t:#x}, which is not a label (8-bit branch out of range?)")
print(f"chkbr: {len(branches)} branches, {len(bad)} bad")
sys.exit(1 if bad else 0)
