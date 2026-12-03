import sys, os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "system"))
import cosim
NV = open(os.path.join(ROOT, "system/testdata/defaults.nv"), "rb").read()

def make(image=None, log=True, nv=NV):
    r = cosim.Radio(nvram=nv, log=log, main_image=image)
    r.main.set_pin("F", 7, 0)
    return r

def run(r, seconds, each=None):
    for _ in range(round(seconds / 0.02)):
        why = r.step(0.02)
        assert why is None, why
        if each: each()

def boot(r):
    run(r, 1.0); r.key("POWER", True); run(r, 1.5); r.key("POWER", False); run(r, 4.0)

def press(r, key, hold=0.2, after=1.0):
    r.key(key, True); run(r, hold); r.key(key, False); run(r, after)

def last_screen(r):
    for t, d, f in reversed(cosim.frames(r.log)):
        if d == "M>S" and 0xF0 <= f[0] <= 0xF8:
            return f
