"""What SUB draws for other values of an F1 00 payload byte: the byte is rewritten on the link
(checksum fixed) and the top half of the LCD saved per value (docs/cw-mod/hooks.md, section 2).
    nix develop -c python3 mods/cw/measure/frame_field.py OUT.png 89=0,1,2,e,13 78=1,2,3"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import *
from PIL import Image, ImageDraw
r = make()
st = {"pos": 0, "f1": False, "len": 0, "delta": 0, "ov": {}, "hdr": []}
orig = r._m2s
def m2s(b):
    s = st
    if s["pos"] == 0:
        if b == 0: return orig(b)
        s["hdr"] = [b]; s["pos"] = 1; return orig(b)
    p = s["pos"]; s["pos"] += 1
    if p < 4:
        s["hdr"].append(b)
        if p == 3:
            s["len"] = (s["hdr"][2] << 8) | b; s["f1"] = s["hdr"][0] == 0xF1 and s["hdr"][1] == 0; s["delta"] = 0
        return orig(b)
    total = 4 + s["len"]
    if s["f1"] and s["ov"]:
        if p - 6 in s["ov"]:
            v = s["ov"][p - 6]; s["delta"] += v - b; b = v
        elif p == total - 2:
            s["ck"] = b; return
        elif p == total - 1:
            ck = ((s["ck"] << 8 | b) + s["delta"]) & 0xFFFF
            orig(ck >> 8); orig(ck & 0xFF); s["pos"] = 0; return
    if p == total - 1: s["pos"] = 0
    return orig(b)
r.main.sci[6].on_tx = m2s
boot(r)
out = sys.argv[1]
tests = []
for a in sys.argv[2:]:
    off, vals = a.split("=")
    for v in vals.split(","):
        tests.append((int(off), int(v, 16)))
ims = []
for off, v in tests:
    st["ov"] = {off: v}
    for _ in range(3):
        r.main.cpu.mem[0xFFBC19] = 1
        r.main.cpu.mem[0xFF817E] |= 2
        run(r, 0.4)
    im = Image.frombytes("RGB", (320, 240), r.lcd_rgb()).crop((0, 0, 320, 120))
    ImageDraw.Draw(im).text((120, 2), f"{off}={v:02x}", fill=(255, 255, 0))
    ims.append(im)
cols = 4; rows = (len(ims) + cols - 1) // cols
m = Image.new("RGB", (cols * 320, rows * 120))
for i, im in enumerate(ims): m.paste(im, ((i % cols) * 320, (i // cols) * 120))
m.save(out)
