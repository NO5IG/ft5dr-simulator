#!/usr/bin/env python3
"""Run every test of the CW mod, in parallel processes; exit non-zero if any fails.

    nix develop -c make -C mods/cw test

  * t_hooks.py                       stock behaviour of the patched image, CW off
  * t_cw.py, one process a scenario  the keyer (A1A image; the MCW image for `mcw`)
  * t_upgrade.py                     stock -> CW image -> stock on one radio, settings kept
  * t_recover.py                     failed writes of the image, then Yaesu's image written back; All Reset
  * system/t_rfmodel.py, main/t_main.py   the simulator's own tests with the STOCK image

Each test's output goes to build/test-NAME.log; the RESULT lines (measurements) and any
failure are printed here.
"""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PY = sys.executable

JOBS = [("hooks", [PY, os.path.join(HERE, "t_hooks.py")])]
JOBS += [(n, [PY, os.path.join(HERE, "t_cw.py"), n])
         for n in ("stock", "straight15", "straight20", "straight25", "iambic", "speed", "emission", "refuse", "mcw", "ctcss")]
JOBS += [("upgrade", [PY, os.path.join(HERE, "t_upgrade.py")]), ("recover", [PY, os.path.join(HERE, "t_recover.py")])]
JOBS += [("rfmodel-stock", [PY, os.path.join(ROOT, "system", "t_rfmodel.py")]),
         ("main-stock", [PY, os.path.join(ROOT, "main", "t_main.py")])]


def main():
    only = sys.argv[1:]
    jobs = [j for j in JOBS if not only or j[0] in only]
    os.makedirs(os.path.join(HERE, "build"), exist_ok=True)
    t0 = time.time()
    procs = []
    for name, cmd in jobs:
        log = os.path.join(HERE, "build", f"test-{name}.log")
        procs.append((name, log, subprocess.Popen(cmd, stdout=open(log, "w"), stderr=subprocess.STDOUT, cwd=ROOT)))
    bad = []
    for name, log, p in procs:
        rc = p.wait()
        text = open(log).read().splitlines()
        n_ok = sum(1 for line in text if line.startswith("ok  "))
        n_fail = sum(1 for line in text if line.startswith("FAIL"))
        print(f"{'ok  ' if rc == 0 else 'FAIL'} {name:14s} exit {rc}, {n_ok} checks ok, {n_fail} failed   ({os.path.relpath(log, ROOT)})")
        for line in text:
            if line.startswith(("FAIL", "RESULT")) or (rc and "Error" in line):
                print("       " + line[:400])
        if rc:
            bad.append(name)
    print(f"{len(jobs)} test programs in {time.time() - t0:.0f} s: " + ("FAILED: " + ", ".join(bad) if bad else "all ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
