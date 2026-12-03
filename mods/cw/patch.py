#!/usr/bin/env python3
"""Generic firmware patcher: put an assembled blob into free flash and redirect hooks to it.

    patch.py --stock STOCK.bin --blob BLOB.bin --at 0x80000 --hooks hooks.txt
             [--symbols blob.sym] --out PATCHED.bin

The stock image is only read.  The patcher refuses to write anything unless

  * the area the blob goes into is erased flash (all 0xFF) in the stock image,
  * every hook finds exactly the original bytes it expects (so a different firmware version, or
    an image that is already patched, fails loudly instead of being corrupted),
  * no two hooks overlap and none overlaps the blob,
  * every replacement is exactly as long as the bytes it replaces.

The hook list is a text file, one hook per line, `#` starts a comment:

    ADDRESS  ORIGINAL-BYTES(hex)  REPLACEMENT

REPLACEMENT is one of

    hex digits        literal bytes
    long:SYMBOL       the symbol's address as 4 bytes, big-endian (a vector or a jump-table entry)
    word:VALUE        a 16-bit big-endian value (number or symbol)
    jsr:SYMBOL        H8 `jsr @SYMBOL:24` (5E aa aa aa), padded with `nop` (00 00) to the length
    jmp:SYMBOL        H8 `jmp @SYMBOL:24` (5A aa aa aa), padded likewise

SYMBOL is looked up in the --symbols file (`nm` output: "address type name"); a number is
accepted in its place.
"""
import argparse
import hashlib
import os
import sys


def die(msg):
    sys.exit(f"patch.py: {msg}")


def load_symbols(path):
    syms = {}
    if path:
        for line in open(path):
            f = line.split()
            if len(f) == 3:
                syms[f[2]] = int(f[0], 16)
    return syms


def value(text, syms):
    if text in syms:
        return syms[text]
    try:
        return int(text, 0)
    except ValueError:
        die(f"unknown symbol {text!r}")


def replacement(spec, n, syms):
    """Bytes for one REPLACEMENT field; n is the length of the original."""
    kind, _, arg = spec.partition(":")
    if not arg:
        try:
            return bytes.fromhex(spec)
        except ValueError:
            die(f"bad replacement {spec!r}")
    v = value(arg, syms)
    if kind == "long":
        return v.to_bytes(4, "big")
    if kind == "word":
        return (v & 0xFFFF).to_bytes(2, "big")
    if kind in ("jsr", "jmp"):
        if not 0 <= v < 1 << 24:
            die(f"{spec}: address {v:#x} does not fit 24 bits")
        if n < 4 or n % 2:
            die(f"{spec}: needs an even number of original bytes, at least 4 (got {n})")
        return bytes([0x5E if kind == "jsr" else 0x5A]) + v.to_bytes(3, "big") + bytes(n - 4)
    die(f"unknown replacement kind {kind!r}")


def parse_hooks(path, syms):
    hooks = []
    for no, line in enumerate(open(path), 1):
        f = line.split("#")[0].split()
        if not f:
            continue
        if len(f) != 3:
            die(f"{path}:{no}: expected ADDRESS ORIGINAL REPLACEMENT")
        addr, orig = int(f[0], 0), bytes.fromhex(f[1])
        new = replacement(f[2], len(orig), syms)
        if len(new) != len(orig):
            die(f"{path}:{no}: replacement is {len(new)} bytes, original {len(orig)}")
        hooks.append((addr, orig, new, f[2]))
    return hooks


def apply(stock, blob, at, hooks):
    """Return the patched image (bytes).  Raises SystemExit on any mismatch."""
    img = bytearray(stock)
    if at < 0 or at + len(blob) > len(img):
        die(f"blob {at:#x}..{at + len(blob):#x} is outside the image")
    if any(b != 0xFF for b in img[at:at + len(blob)]):
        die(f"blob area {at:#x}..{at + len(blob):#x} is not erased flash in the stock image")
    spans = [(at, at + len(blob), "blob")]
    for addr, orig, new, spec in hooks:
        have = bytes(img[addr:addr + len(orig)])
        if have != orig:
            die(f"hook at {addr:#x}: expected {orig.hex()}, the image has {have.hex()}; nothing written")
        for lo, hi, what in spans:
            if addr < hi and lo < addr + len(orig):
                die(f"hook at {addr:#x} overlaps {what}")
        spans.append((addr, addr + len(orig), f"hook at {addr:#x}"))
    img[at:at + len(blob)] = blob
    for addr, orig, new, spec in hooks:
        img[addr:addr + len(new)] = new
    return bytes(img)


def main():
    ap = argparse.ArgumentParser(description="Patch a blob and hooks into a copy of a firmware image.")
    ap.add_argument("--stock", required=True, help="the unmodified image (only read)")
    ap.add_argument("--blob", required=True, help="assembled code, a raw binary")
    ap.add_argument("--at", required=True, type=lambda s: int(s, 0), help="address the blob was linked at")
    ap.add_argument("--hooks", required=True, help="hook list (see the top of this file)")
    ap.add_argument("--symbols", help="nm output of the linked blob, for long:/jsr:/jmp: replacements")
    ap.add_argument("--out", required=True, help="patched image to write")
    a = ap.parse_args()
    if os.path.exists(a.out) and os.path.samefile(a.stock, a.out):
        die("--out is the stock image; refusing to overwrite it")
    stock = open(a.stock, "rb").read()
    blob = open(a.blob, "rb").read()
    hooks = parse_hooks(a.hooks, load_symbols(a.symbols))
    img = apply(stock, blob, a.at, hooks)
    with open(a.out, "wb") as f:
        f.write(img)
    print(f"blob  {a.at:#08x}..{a.at + len(blob):#08x}  {len(blob)} bytes")
    for addr, orig, new, spec in hooks:
        print(f"hook  {addr:#08x}  {orig.hex()} -> {new.hex()}  ({spec})")
    print(f"stock {hashlib.sha256(stock).hexdigest()[:16]}  ->  {a.out} {hashlib.sha256(img).hexdigest()[:16]}"
          f"  ({sum(x != y for x, y in zip(stock, img))} bytes differ)")


if __name__ == "__main__":
    main()
