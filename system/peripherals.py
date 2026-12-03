"""Stand-ins for the three devices outside the SUB CPU: microSD card, GPS receiver, Bluetooth module.

    SdCardDir(path)                        a host directory as an SDHC card in the SDHI slot
    GpsReceiver(sub, lat, lon, alt_m, ..)  MediaTek-style NMEA receiver on SCI2, 9600 baud, power on P15
    BluetoothModule(sub)                   AT-command Bluetooth module on SCI3, 115200 baud, power on P22
    attach_all(radio, sd_dir, gps)         all three on a cosim.Radio; returns a `Peripherals`

What the firmware expects of each device, with addresses, is in docs/peripherals.md.


Integration: what cosim.Radio has to call
=========================================

    import peripherals

    Radio.__init__ (after self.sub exists):
        self.peripherals = peripherals.attach_all(self, sd_dir=None, gps=True)
            # gps may also be a dict of GpsReceiver arguments:
            #   gps=dict(lat=35.68, lon=139.77, alt_m=40.0, utc_start=datetime.datetime(...))
            # attach_all also sets radio.peripherals itself.

    Radio.step():
        nothing.  Every device runs from events on SUB's virtual clock (sub.after / sub.now);
        there is no poll call and nothing here reads the wall clock.  Files the radio wrote are
        copied back to the host directory `sync_delay` (1 s) of virtual time after the last
        sector write, from inside sub.step().

    Radio.insert_sd(path):
        self.peripherals.insert_sd(path)      # path of a directory, or None to take the card out
            # None: card-detect drops, pending writes are copied to the directory first.
            # a path: the image is rebuilt from the directory (so files added on the host while
            # the card was out are seen) and the card is inserted.

    Radio.reset() (battery out and in: after the new/reset SUB machine is in self.sub):
        self.peripherals.rebind(self.sub)
            # re-installs the serial and port hooks, keeps the card in the slot (syncing what
            # was written), the GPS position and clock and the Bluetooth pairing list.  Works
            # with the same machine object after sub.reset(), or with a new one.  It must be
            # called: sub.reset() drops the devices' scheduled events (the GPS would stay
            # silent), and the firmware only mounts a card on the insertion event that
            # rebind() raises again.

    process exit / Radio teardown (optional):
        self.peripherals.close()              # copies outstanding SD writes back, detaches all

    attach_all() may be called again on the same radio (e.g. to change the GPS arguments): the
    previous set is closed first, so devices never double up.

    Radio.status() may merge self.peripherals.status() (plain dict: card, files synced, GPS fix,
    Bluetooth state).

    User-facing knobs: radio.peripherals.gps.set_position(lat, lon, alt_m, speed_kn, course),
    .gps.set_fix(bool); radio.peripherals.bt.devices (headsets "in range", see BluetoothModule).

Requires mkfs.fat (dosfstools) and mcopy (mtools) on PATH for the SD card; `nix develop` has both.
"""
import datetime
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "sub"))
from ft5dsub.sdhi import SDCard          # noqa: E402

PDR, PODR = 0x8C000, 0x8C020             # RX port direction / output data registers, + port number


def _pin(m, port, bit):
    """Level the firmware drives on a port pin: True/False, or None while the pin is an input."""
    if not m.io.get(PDR + port, 0) >> bit & 1:
        return None
    return bool(m.io.get(PODR + port, 0) >> bit & 1)


class _Hub:
    """One per SUB machine: fans the machine's single on_port callback and the SCI transmit
    callbacks out to the devices.  A device that is attached again under the same name replaces
    the old one, so rebinding after a reset never stacks callbacks."""

    def __init__(self, m):
        self.m = m
        self.port_watchers = {}              # name -> fn()
        self.tx_watchers = {}                # SCI number -> {name: fn(byte)}
        prev = m.on_port

        def on_port(port, latch, ddr):
            if prev:
                prev(port, latch, ddr)
            for fn in list(self.port_watchers.values()):
                fn()
        m.on_port = on_port

    def watch_tx(self, n, name, fn):
        if n not in self.tx_watchers:
            self.tx_watchers[n] = {}
            sci, prev, table = self.m.sci[n], self.m.sci[n].on_tx, self.tx_watchers[n]

            def on_tx(b):
                if prev:
                    prev(b)
                for f in list(table.values()):
                    f(b)
            sci.on_tx = on_tx
        self.tx_watchers[n][name] = fn


def _hub(m):
    hub = getattr(m, "_peripheral_hub", None)
    if hub is None or hub.m is not m:
        hub = m._peripheral_hub = _Hub(m)
    return hub


def _watch_ports(m, name, fn):
    """Call fn() after every write the firmware makes to a port register."""
    _hub(m).port_watchers[name] = fn


def _chain_tx(m, n, name, fn):
    """Call fn(byte) for every byte the firmware sends on SCI n (keeps any earlier on_tx)."""
    _hub(m).watch_tx(n, name, fn)


# ======================================================================================
# microSD
# ======================================================================================
class SdCardDir:
    """A host directory presented to the SUB firmware as an SDHC card."""

    SKIP = ("__MACOSX",)

    def __init__(self, path, size_mb=256, label="FT5D", sync_delay=1.0, mirror_deletes=False):
        self.path = os.path.abspath(path)
        self.size_mb = size_mb
        self.label = label
        self.sync_delay = sync_delay          # virtual seconds without a write before copying back
        self.mirror_deletes = mirror_deletes
        self.m = None
        self.card = None
        self.image = None
        self.synced = 0                       # files copied back to the host so far
        self.sync_count = 0
        self.last_error = None
        self._gen = 0
        self._dirty = False
        self._armed = False                   # an idle check is scheduled on the machine
        self._last_write = 0.0
        self._on_card = set()                 # relative paths seen on the card at the last sync
        for tool in ("mkfs.fat", "mcopy"):
            if not shutil.which(tool):
                raise RuntimeError(f"{tool} not found (`nix develop` provides dosfstools and mtools)")
        os.makedirs(self.path, exist_ok=True)

    # ---- image -------------------------------------------------------------
    def _entries(self):
        return [os.path.join(self.path, n) for n in sorted(os.listdir(self.path))
                if not n.startswith(".") and n not in self.SKIP]

    def build(self):
        """(Re)build the FAT32 image from the directory; returns a fresh SDCard."""
        with tempfile.TemporaryDirectory(prefix="ft5dr-sd-") as tmp:
            img = os.path.join(tmp, "card.img")
            subprocess.run(["mkfs.fat", "-F", "32", "-n", self.label, "-C", img, str(self.size_mb * 1024)],
                           check=True, stdout=subprocess.DEVNULL)
            entries = self._entries()
            if entries:
                subprocess.run(["mcopy", "-s", "-Q", "-m", "-i", img] + entries + ["::/"], check=True,
                               env=dict(os.environ, MTOOLS_SKIP_CHECK="1"))
            with open(img, "rb") as f:
                self.image = bytearray(f.read())
        self.card = SDCard(self.image)
        self.card.on_write = self._wrote
        self._dirty = False
        self._on_card = {rel for rel, _ in self.files()}
        return self.card

    # ---- slot --------------------------------------------------------------
    def attach(self, m):
        """Put the card in the slot of SUB machine `m` (rebuilding the image from the directory)."""
        if self.m is not None and self.m.sdhi.card is self.card and self.card is not None:
            self.eject()
        self.m = m
        self._gen += 1
        self._armed = False                   # a machine reset drops scheduled events
        m.sdhi.insert(self.build())

    def rebind(self, m):
        """After a reset of the machine.  A card that the reset left in the slot stays (same
        image, nothing rebuilt); what was written before the reset is copied back now, and the
        SDHI's card-insertion flag is raised again, as it is when the interface starts with a
        card present: the firmware mounts a card only on that event (measured: with the card
        merely present after Machine.reset() it is never mounted, and a removal + insertion
        event pair at that moment is not recognised either).  Otherwise this is attach()."""
        if self.card is not None and m.sdhi.card is self.card:
            self.m = m
            self._gen += 1
            self._armed = False
            if self._dirty:
                self.sync()
            m.sdhi.insert(self.card)
        else:
            self.attach(m)

    def eject(self):
        """Take the card out; what the radio wrote is copied to the directory first."""
        m, self.m = self.m, None
        self._gen += 1
        self._armed = False
        if m is not None and m.sdhi.card is self.card:
            m.sdhi.eject()
        if self._dirty:
            self.sync()

    close = eject

    @property
    def inserted(self):
        return self.m is not None and self.m.sdhi.card is self.card

    # ---- copying back --------------------------------------------------------
    def _wrote(self):
        self._dirty = True
        m = self.m
        if m is None:
            return
        self._last_write = m.now
        if not self._armed:
            self._armed = True
            m.after(self.sync_delay, self._idle_check, self._gen)

    def _idle_check(self, gen):
        self._armed = False
        m = self.m
        if gen != self._gen or m is None or not self._dirty:
            return
        quiet = m.now - self._last_write
        if quiet + 1e-6 < self.sync_delay or m.sdhi.xfer:
            self._armed = True
            m.after(max(self.sync_delay - quiet, 0.05), self._idle_check, gen)
            return
        self.sync()

    def sync(self):
        """Copy the card's files into the directory.  Returns True if the image could be read."""
        self.sync_count += 1
        with tempfile.TemporaryDirectory(prefix="ft5dr-sd-") as tmp:
            img, out = os.path.join(tmp, "card.img"), os.path.join(tmp, "out")
            os.mkdir(out)
            with open(img, "wb") as f:
                f.write(self.image)
            r = subprocess.run(["mcopy", "-s", "-n", "-m", "-Q", "-i", img, "::/", out], stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, env=dict(os.environ, MTOOLS_SKIP_CHECK="1"))
            seen = set()
            for root, _, files in os.walk(out):
                rel = os.path.relpath(root, out)
                os.makedirs(os.path.join(self.path, rel), exist_ok=True)
                for name in files:
                    src, dst = os.path.join(root, name), os.path.normpath(os.path.join(self.path, rel, name))
                    seen.add(os.path.normpath(os.path.join(rel, name)))
                    if not os.path.exists(dst) or _differs(src, dst):
                        shutil.copyfile(src, dst)
                        shutil.copystat(src, dst)
                        self.synced += 1
            if r.returncode:
                # a file system caught mid-update (or freshly being formatted): keep what could be read
                self.last_error = r.stderr.decode("latin-1").strip()
                return False
            self.last_error = None
            if self.mirror_deletes:
                for rel in self._on_card - seen:
                    try:
                        os.unlink(os.path.join(self.path, rel))
                    except OSError:
                        pass
            self._on_card = seen
            self._dirty = False
            return True

    def files(self):
        """Relative paths and sizes of what is in the host directory now."""
        out = []
        for root, dirs, files in os.walk(self.path):
            dirs[:] = sorted(x for x in dirs if not x.startswith(".") and x not in self.SKIP)
            for name in sorted(files):
                if not name.startswith("."):
                    full = os.path.join(root, name)
                    out.append((os.path.relpath(full, self.path), os.path.getsize(full)))
        return out


def _differs(a, b):
    if os.path.getsize(a) != os.path.getsize(b):
        return True
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return fa.read() != fb.read()


# ======================================================================================
# GPS
# ======================================================================================
def nmea(body):
    """'GPGGA,...' -> b'$GPGGA,...*hh\\r\\n'."""
    cs = 0
    for c in body.encode("ascii"):
        cs ^= c
    return f"${body}*{cs:02X}\r\n".encode("ascii")


class GpsReceiver:
    """MediaTek MT33xx-style receiver on SUB SCI2 (9600 baud), powered by P15."""

    PORT, BIT = 1, 5
    #          PRN el  az  SNR
    SKY = ((2, 67, 41, 44), (5, 51, 290, 41), (7, 12, 110, 28), (13, 73, 198, 46), (15, 34, 173, 38),
           (20, 25, 310, 33), (21, 8, 233, 24), (24, 15, 60, 30), (29, 47, 85, 40), (30, 39, 142, 37))
    ACKED = (220, 225, 251, 286, 300, 301, 313, 314, 319, 330, 386, 397)

    def __init__(self, m, lat=35.6812, lon=139.7671, alt_m=40.0, utc_start=None, ttff=3.0,
                 speed_kn=0.0, course=0.0):
        self.m = m
        self.sci = m.sci[2]
        self.lat, self.lon, self.alt = lat, lon, alt_m
        self.speed_kn, self.course = speed_kn, course
        self.utc_start = utc_start or datetime.datetime(2026, 1, 1, 12, 0, 0)
        if self.utc_start.tzinfo is not None:
            self.utc_start = self.utc_start.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        self._t0 = m.now                    # virtual time that utc_start corresponds to
        self.ttff = ttff                    # virtual seconds from power-up (or restart) to the first fix
        self.have_sky = True                # set_fix(False): antenna covered, no satellites
        self.powered = False
        self.fix = False
        self.rates = {"GLL": 0, "RMC": 1, "VTG": 1, "GGA": 1, "GSA": 1, "GSV": 1}
        self.commands = []                  # (virtual time, sentence) received from the firmware
        self.sentences = 0
        self._gen = 0
        self._fix_at = None
        self._line = bytearray()
        self._n = 0
        _chain_tx(m, 2, "gps", self._rx)
        _watch_ports(m, "gps", self._power_check)
        self._power_check()

    # ---- what the user sets ---------------------------------------------------
    def set_position(self, lat=None, lon=None, alt_m=None, speed_kn=None, course=None):
        if lat is not None:
            self.lat = float(lat)
        if lon is not None:
            self.lon = float(lon)
        if alt_m is not None:
            self.alt = float(alt_m)
        if speed_kn is not None:
            self.speed_kn = float(speed_kn)
        if course is not None:
            self.course = float(course) % 360.0

    def set_fix(self, ok):
        """False: the receiver loses the sky (no satellites, no fix).  True: it sees them again and
        fixes `ttff` seconds later."""
        ok = bool(ok)
        if ok and not self.have_sky:
            self._fix_at = self.m.now + self.ttff
        self.have_sky = ok
        if not ok:
            self.fix = False

    def utc(self):
        return self.utc_start + datetime.timedelta(seconds=self.m.now - self._t0)

    def detach(self):
        """Disconnect from the machine for good (a replacement is being attached)."""
        self._gen += 1
        self.powered = False
        hub = _hub(self.m)
        if hub.port_watchers.get("gps") == self._power_check:
            del hub.port_watchers["gps"]
            hub.tx_watchers.get(2, {}).pop("gps", None)

    # ---- power ------------------------------------------------------------------
    def _power_check(self):
        on = _pin(self.m, self.PORT, self.BIT) is True
        if on == self.powered:
            return
        self.powered = on
        self._gen += 1
        self._line.clear()
        if on:
            self.rates = {"GLL": 0, "RMC": 1, "VTG": 1, "GGA": 1, "GSA": 1, "GSV": 1}
            self._boot(0.3)
        else:
            self.fix = False
            self.sci.rxq.clear()

    def _boot(self, delay):
        self.fix = False
        self._n = 0
        self._fix_at = self.m.now + delay + self.ttff
        self.m.after(delay, self._hello, self._gen)

    def _hello(self, gen):
        if gen != self._gen:
            return
        self._send(nmea("PMTK011,MTKGPS") + nmea("PMTK010,001"))
        self.m.after(0.7, self._tick, gen)

    def _send(self, data):
        if self.powered:
            self.sci.rx(data)

    # ---- once a second ------------------------------------------------------------
    def _tick(self, gen):
        if gen != self._gen or not self.powered:
            return
        self.m.after(1.0, self._tick, gen)
        if self.have_sky and not self.fix and self._fix_at is not None and self.m.now >= self._fix_at:
            self.fix = True
        self._n += 1
        out = bytearray()
        for name in ("GGA", "GSA", "GSV", "RMC", "VTG", "GLL"):
            rate = self.rates.get(name, 0)
            if rate and self._n % rate == 0:
                out += getattr(self, "_" + name.lower())()
        self.sentences += out.count(b"$")
        self._send(bytes(out))

    @staticmethod
    def _dm(v, deg_digits, pos, neg):
        hemi = pos if v >= 0 else neg
        v = abs(v)
        d = int(v)
        mnt = (v - d) * 60.0
        if round(mnt, 4) >= 60.0:
            d, mnt = d + 1, 0.0
        return f"{d:0{deg_digits}d}{mnt:07.4f},{hemi}"

    def _pos(self):
        return self._dm(self.lat, 2, "N", "S") + "," + self._dm(self.lon, 3, "E", "W")

    def _used(self):
        return [s for s in self.SKY if s[3] >= 28][:12] if self.fix else []

    def _hms(self):
        t = self.utc()
        return t.strftime("%H%M%S") + f".{t.microsecond // 1000:03d}"

    def _gga(self):
        if not self.fix:
            return nmea(f"GPGGA,{self._hms()},,,,,0,0,,,M,,M,,")
        return nmea(f"GPGGA,{self._hms()},{self._pos()},1,{len(self._used()):02d},0.92,{self.alt:.1f},M,"
                    f"36.7,M,,")

    def _gsa(self):
        used = self._used()
        prns = ",".join([f"{s[0]:02d}" for s in used] + [""] * (12 - len(used)))
        if not self.fix:
            return nmea(f"GPGSA,A,1,{prns},,,")
        return nmea(f"GPGSA,A,3,{prns},1.21,0.92,0.79")

    def _gsv(self):
        sky = self.SKY if self.have_sky else ()
        if not sky:
            return nmea("GPGSV,1,1,00")
        out = bytearray()
        total = (len(sky) + 3) // 4
        for i in range(total):
            part = "".join(f",{p:02d},{el:02d},{az:03d},{snr:02d}" for p, el, az, snr in sky[4 * i:4 * i + 4])
            out += nmea(f"GPGSV,{total},{i + 1},{len(sky):02d}{part}")
        return bytes(out)

    def _rmc(self):
        t = self.utc()
        if not self.fix:
            return nmea(f"GPRMC,{self._hms()},V,,,,,0.00,0.00,{t.strftime('%d%m%y')},,,N")
        return nmea(f"GPRMC,{self._hms()},A,{self._pos()},{self.speed_kn:.2f},{self.course:.2f},"
                    f"{t.strftime('%d%m%y')},,,A")

    def _vtg(self):
        if not self.fix:
            return nmea("GPVTG,0.00,T,,M,0.00,N,0.00,K,N")
        return nmea(f"GPVTG,{self.course:.2f},T,,M,{self.speed_kn:.2f},N,{self.speed_kn * 1.852:.2f},K,A")

    def _gll(self):
        if not self.fix:
            return nmea(f"GPGLL,,,,,{self._hms()},V,N")
        return nmea(f"GPGLL,{self._pos()},{self._hms()},A,A")

    # ---- commands from the firmware ---------------------------------------------------
    def _rx(self, b):
        if not self.powered:
            return
        if b == 0x24:
            self._line.clear()
        self._line.append(b)
        if b == 0x0A or len(self._line) > 255:
            line, self._line = bytes(self._line), bytearray()
            self._command(line.strip())

    def _command(self, line):
        self.commands.append((self.m.now, line.decode("latin-1")))
        del self.commands[:-200]
        if not line.startswith(b"$PMTK") or b"*" not in line:
            return
        body, _, cs = line[1:].rpartition(b"*")
        want = 0
        for c in body:
            want ^= c
        try:
            if int(cs[:2], 16) != want:
                return                      # a real receiver ignores a sentence with a bad checksum
            f = body.decode("ascii").split(",")
            cmd = int(f[0][4:])
        except ValueError:
            return
        gen = self._gen
        if cmd in (101, 102, 103, 104):     # hot / warm / cold / full cold restart: no ack, the receiver reboots
            self._gen += 1
            self.sci.rxq.clear()
            self._boot(0.5)
            return
        flag = 3
        if cmd == 314:
            names = ("GLL", "RMC", "VTG", "GGA", "GSA", "GSV")
            if len(f) > 1 and f[1] == "-1":
                self.rates = {"GLL": 0, "RMC": 1, "VTG": 1, "GGA": 1, "GSA": 1, "GSV": 1}
            elif len(f) >= 7:
                try:
                    self.rates = {n: max(0, min(5, int(v))) for n, v in zip(names, f[1:7])}
                except ValueError:
                    flag = 2
            else:
                flag = 2
        elif cmd == 605:
            self.m.after(0.02, self._reply, gen, nmea("PMTK705,AXN_5.1.7_3339_13101700,0000,PA6H,1.0"))
            return
        elif cmd not in self.ACKED:
            flag = 1                        # valid packet, command not supported
        self.m.after(0.02, self._reply, gen, nmea(f"PMTK001,{cmd},{flag}"))

    def _reply(self, gen, data):
        if gen == self._gen:
            self._send(data)


# ======================================================================================
# Bluetooth
# ======================================================================================
class BluetoothModule:
    """The newer of the two Bluetooth modules the firmware knows: an AT-command module (the
    command set is Feasycom's FSC-BT series; which part Yaesu fits is not known) on SUB SCI3,
    115200 baud.  P22 is its supply and P87 its reset (released 10 ms after P22 goes high).

    It only has to make the firmware's handshake and menus work; there is no audio.  `devices`
    is a list of (name, "12 hex digit address") headsets that are in range and in pairing mode:
    a SEARCH from the menu lists them, CONNECT pairs.  With the default (none) a search finds
    nothing, as with no headset nearby."""

    VERSION = "+VER=6.1.5,FSC-BT1026"        # only the first four characters matter to the firmware
    SCAN_TIME = 10.24                        # seconds an inquiry lasts (8 x 1.28 s, the Bluetooth default)

    def __init__(self, m, devices=(), paired=()):
        self.m = m
        self.sci = m.sci[3]
        self.devices = [(n, a.upper()) for n, a in devices]     # in range
        self.paired = [(n, a.upper()) for n, a in paired]       # the module's own pairing memory
        self.powered = False
        self.connected = None                # (name, address) of the headset on the HFP link
        self.audio = False
        self.scanning = False
        self.settings = {}                   # AUTOLINK, MICGAIN, ... as last set by the firmware
        self.lines = []                      # (virtual time, 'rx' | 'tx' | 'pin', text): the conversation
        self._line = bytearray()
        self._gen = 0
        self._scan_gen = 0
        self._pins = None
        _chain_tx(m, 3, "bt", self._rx)
        _watch_ports(m, "bt", self._pin_check)
        self._pin_check()

    def _log(self, kind, text):
        self.lines.append((self.m.now, kind, text))
        del self.lines[:-400]

    # ---- power and reset -----------------------------------------------------------
    def _pin_check(self):
        m = self.m
        pins = (_pin(m, 2, 2), _pin(m, 2, 4), _pin(m, 8, 7))
        if pins == self._pins:
            return
        self._pins = pins
        self._log("pin", "P22=%s P24=%s P87=%s" % pins)
        on = pins[0] is True and pins[2] is True
        if on != self.powered:
            self.powered = on
            self._gen += 1
            self._scan_gen += 1
            self._line.clear()
            self.connected, self.audio, self.scanning = None, False, False
            if on:
                self.m.after(0.35, self._greet, self._gen)
            else:
                self.sci.rxq.clear()

    def _greet(self, gen):
        if gen != self._gen:
            return
        self.send(self.VERSION)
        self.send("+DEVSTAT=1")
        self.send("+HFPSTAT=1")

    def send(self, text):
        """One line from the module to the firmware."""
        if self.powered:
            self._log("tx", text)
            self.sci.rx(text.encode("latin-1") + b"\r\n")

    def _later(self, delay, text, gen=None, scan=None):
        self.m.after(delay, self._send_if, text, self._gen if gen is None else gen, scan)

    def _send_if(self, text, gen, scan):
        if gen == self._gen and (scan is None or scan == self._scan_gen):
            if callable(text):
                text()
            else:
                self.send(text)

    # ---- commands ------------------------------------------------------------------
    def _rx(self, b):
        if not self.powered:
            return
        self._line.append(b)
        if b == 0x0A or len(self._line) > 255:
            line, self._line = bytes(self._line), bytearray()
            text = line.decode("latin-1").strip()
            self._log("rx", text)
            if text:
                self.m.after(0.005, self._command, text, self._gen)

    def _find(self, addr, where):
        for n, a in where:
            if a == addr:
                return n, a
        return None

    def _command(self, text, gen):
        if gen != self._gen:
            return
        if not text.upper().startswith("AT+"):
            return self.send("ERROR")
        name, _, arg = text[3:].partition("=")
        name = name.upper()
        if name == "SCAN":
            self.send("OK")
            self._scan_gen += 1
            if arg == "1":
                self.scanning = True
                self.send("+DEVSTAT=9")              # 1 = on, 8 = inquiry running
                for i, (n, a) in enumerate(self.devices[:8]):
                    self._later(1.3 + 0.7 * i, f"+SCAN={i + 1},0,{a},{-48 - 3 * i},{len(n)},{n}",
                                scan=self._scan_gen)
                self._later(self.SCAN_TIME, self._scan_done, scan=self._scan_gen)
            elif self.scanning:
                self._scan_done()
        elif name == "HFPCONN":
            self.send("OK")
            dev = self._find(arg.upper(), self.devices) if arg else \
                next((d for d in self.paired if d in self.devices), None)
            if dev and not self.connected:
                self.send("+HFPSTAT=2")
                self._later(1.5, lambda: self._link(dev))
            elif arg and not self.connected:
                self.send("+HFPSTAT=2")
                self._later(5.0, "+HFPSTAT=1")
        elif name == "HFPAUDIO":
            self.send("OK")
            if self.connected:
                self.audio = arg == "1"
                self.send("+HFPAUDIO=%d" % self.audio)
                self.send("+HFPSTAT=6" if self.audio else "+HFPSTAT=3")
        elif name == "DSCA":
            self.send("OK")
            if self.connected:
                self.connected, self.audio = None, False
                self.send("+HFPSTAT=1")
        elif name == "PLIST" and not arg:
            for i, (n, a) in enumerate(self.paired[:8]):
                self.send(f"+PLIST={i + 1},{a},{n}")
            self.send("+PLIST=E")
            self.send("OK")
        elif name == "RESTORE":
            self.send("OK")
            self.paired.clear()
            self.settings.clear()
            self.connected, self.audio, self.scanning = None, False, False
            self._gen += 1
            self._scan_gen += 1
            self.m.after(0.8, self._greet, self._gen)
        elif name == "VER":
            self.send(self.VERSION)
            self.send("OK")
        elif name in ("AUTOLINK", "MICGAIN", "SPKGAIN", "MICEN"):
            self.settings[name] = arg
            self.send("OK")
        else:
            self.send("ERROR")

    def _scan_done(self):
        self.scanning = False
        self._scan_gen += 1
        self.send("+DEVSTAT=1")

    def _link(self, dev):
        self.connected = dev
        if dev in self.paired:
            self.paired.remove(dev)
        self.paired.insert(0, dev)
        self.send(f"+HFPDEV={dev[1]},{dev[0]}")
        self.send("+HFPSTAT=3")

    def detach(self):
        """Disconnect from the machine for good (a replacement is being attached)."""
        self._gen += 1
        self._scan_gen += 1
        self.powered = False
        hub = _hub(self.m)
        if hub.port_watchers.get("bt") == self._pin_check:
            del hub.port_watchers["bt"]
            hub.tx_watchers.get(3, {}).pop("bt", None)

    def drop_link(self):
        """The headset was switched off or went out of range."""
        if self.connected:
            self.connected, self.audio = None, False
            self.send("+HFPSTAT=1")


# ======================================================================================
# everything on a Radio
# ======================================================================================
class Peripherals:
    """The three devices of one radio.  See "Integration" at the top of this file."""

    def __init__(self, sub, sd_dir=None, gps=True, bluetooth=True):
        self.sub = sub
        self.sd = None
        self.gps = None
        self.bt = None
        if gps:
            self.gps = GpsReceiver(sub, **(gps if isinstance(gps, dict) else {}))
        if bluetooth:
            self.bt = BluetoothModule(sub, **(bluetooth if isinstance(bluetooth, dict) else {}))
        if sd_dir:
            self.insert_sd(sd_dir)

    def insert_sd(self, path):
        """A card holding the files of directory `path`, or None to take the card out."""
        if self.sd:
            self.sd.eject()
            self.sd = None
        if path:
            self.sd = SdCardDir(path)
            self.sd.attach(self.sub)

    def rebind(self, sub):
        """After a reset: `sub` is the machine the devices are connected to from now on."""
        self.sub = sub
        if self.gps:
            old = self.gps
            now = old.utc()
            old.detach()
            self.gps = GpsReceiver(sub, old.lat, old.lon, old.alt, utc_start=now, ttff=old.ttff,
                                   speed_kn=old.speed_kn, course=old.course)
            self.gps.have_sky = old.have_sky
        if self.bt:
            self.bt.detach()
            self.bt = BluetoothModule(sub, devices=self.bt.devices, paired=self.bt.paired)
        if self.sd:
            self.sd.rebind(sub)

    def close(self):
        """Take the card out (copying outstanding writes to the directory) and silence the GPS
        receiver and the Bluetooth module."""
        if self.sd:
            self.sd.eject()
            self.sd = None
        if self.gps:
            self.gps.detach()
        if self.bt:
            self.bt.detach()

    def status(self):
        out = {}
        if self.sd:
            out["sd"] = {"dir": self.sd.path, "inserted": self.sd.inserted, "files_synced": self.sd.synced,
                         "blocks_written": self.sd.card.writes if self.sd.card else 0}
        else:
            out["sd"] = None
        if self.gps:
            g = self.gps
            out["gps"] = {"powered": g.powered, "fix": g.fix, "lat": g.lat, "lon": g.lon, "alt_m": g.alt,
                          "utc": g.utc().isoformat(timespec="seconds")}
        if self.bt:
            b = self.bt
            out["bluetooth"] = {"powered": b.powered, "scanning": b.scanning,
                                "connected": b.connected[0] if b.connected else None}
        return out


def attach_all(radio, sd_dir=None, gps=True):
    """Wire a card (if `sd_dir`), the GPS receiver (unless gps is False; a dict gives GpsReceiver
    arguments) and the Bluetooth module to cosim.Radio `radio`.  Returns the Peripherals object,
    which is also left in radio.peripherals."""
    old = getattr(radio, "peripherals", None)
    if old is not None:                      # called again on the same radio: replace, do not add
        old.close()
    radio.peripherals = Peripherals(radio.sub, sd_dir=sd_dir, gps=gps)
    return radio.peripherals
