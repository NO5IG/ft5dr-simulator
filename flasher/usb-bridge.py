#!/usr/bin/env python3
"""Byte pipe between a TCP port and the Renesas boot device's two bulk endpoints (Linux, macOS).

    python3 flasher/usb-bridge.py [--port 8025]
    node flasher/ft5d-flash.mjs probe --main --sim 127.0.0.1:8025

A way to run the command-line flasher on real hardware without the Node `usb` package: the
flasher's TCP transport (the one the simulator tests use) connects here, and this forwards the
bytes unchanged to endpoint OUT and back from endpoint IN.  It adds, removes and interprets
nothing.  Exactly one device 045b:0025 must be present; nothing else is ever opened.

Needs pyusb and write access to the device node (a udev rule, or run with sudo).
"""
import argparse
import socket
import sys
import threading

import usb.core
import usb.util

VID, PID = 0x045B, 0x0025


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8025)
    ap.add_argument("--list", action="store_true", help="show the device and its endpoints, open nothing")
    ap.add_argument("--verbose", "-v", action="store_true", help="print every byte in both directions")
    a = ap.parse_args()

    devs = list(usb.core.find(find_all=True, idVendor=VID, idProduct=PID))
    if len(devs) != 1:
        sys.exit(f"{len(devs)} devices {VID:04x}:{PID:04x} found; exactly one is needed")
    dev = devs[0]
    intf = dev[0][(0, 0)]
    eps = [e for e in intf if usb.util.endpoint_type(e.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK]
    out = next(e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT)
    inn = next(e for e in eps if usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN)
    print(f"device {VID:04x}:{PID:04x} bus {dev.bus} address {dev.address}: interface {intf.bInterfaceNumber} class {intf.bInterfaceClass:#x}, "
          f"OUT {out.bEndpointAddress:#04x} ({out.wMaxPacketSize}), IN {inn.bEndpointAddress:#04x} ({inn.wMaxPacketSize})", flush=True)
    if a.list:
        return

    if dev.is_kernel_driver_active(intf.bInterfaceNumber):
        sys.exit("a kernel driver holds the interface; not touching it")
    usb.util.claim_interface(dev, intf.bInterfaceNumber)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", a.port))
    srv.listen(1)
    print(f"listening on 127.0.0.1:{a.port}", flush=True)
    while True:
        conn, _ = srv.accept()
        print("flasher connected", flush=True)
        alive = [True]

        def pump_in():
            while alive[0]:
                try:
                    data = bytes(inn.read(4096, timeout=200))
                except usb.core.USBTimeoutError:
                    continue
                except usb.core.USBError as e:
                    print(f"USB read error: {e}", flush=True)
                    alive[0] = False
                    try:
                        conn.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
                if data:
                    if a.verbose:
                        print(f"  IN  {data.hex(' ')}", flush=True)
                    try:
                        conn.sendall(data)
                    except OSError:
                        return

        t = threading.Thread(target=pump_in, daemon=True)
        t.start()
        try:
            while True:
                data = conn.recv(4096)
                if not data:
                    break
                if a.verbose:
                    print(f"  OUT {data[:64].hex(' ')}{' ...' if len(data) > 64 else ''}", flush=True)
                out.write(data, timeout=5000)
        except (OSError, usb.core.USBError) as e:
            print(f"error: {e}", flush=True)
        alive[0] = False
        t.join()
        conn.close()
        print("flasher disconnected", flush=True)


if __name__ == "__main__":
    main()
