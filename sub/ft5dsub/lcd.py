"""The LCD module on the SUB CPU's external bus: an ILI9342C-class controller (320x240, 16 bpp).

Identified from the initialisation sequence the firmware sends (README "LCD"): command C8h with
parameters FF 93 42 is the ILI9342C "set EXTC" unlock.  Only what the firmware uses is modelled:
the column/page window, memory write, MADCTL, display on/off, sleep and inversion flags.

The bus is the CS2 area (0x06000000), 16 bits wide.  Commands and parameters are written as
bytes, pixels as 16-bit RGB565 words; port P82 is the D/C line (0 = command)."""
import numpy as np

W, H = 320, 240


class LCD:
    def __init__(self):
        self.fb = np.zeros((H, W), dtype=np.uint16)       # GRAM, RGB565
        self.cmd = None
        self.params = []
        self.x0, self.x1, self.y0, self.y1 = 0, W - 1, 0, H - 1
        self.x, self.y = 0, 0
        self.madctl = 0
        self.display_on = False
        self.sleeping = True
        self.inverted = False
        self.pixels_written = 0
        self.frames = 0                 # RAMWR commands seen
        self.log = []                   # (command, [parameters]) for everything except pixel data
        self._half = None
        self.on_update = None           # callable() after pixel data was written

    # ---- bus ------------------------------------------------------------
    def command(self, c):
        self.cmd, self.params, self._half = c, [], None
        self.log.append((c, self.params))
        del self.log[:-500]
        if c == 0x2C:
            self.x, self.y = self.x0, self.y0
            self.frames += 1
        elif c == 0x01:
            self.display_on, self.sleeping, self.inverted, self.madctl = False, True, False, 0
            self.x0, self.x1, self.y0, self.y1 = 0, W - 1, 0, H - 1
        elif c == 0x10:
            self.sleeping = True
        elif c == 0x11:
            self.sleeping = False
        elif c == 0x20:
            self.inverted = False
        elif c == 0x21:
            self.inverted = True
        elif c == 0x28:
            self.display_on = False
        elif c == 0x29:
            self.display_on = True

    def data(self, v, size):
        c = self.cmd
        if c == 0x2C or c == 0x3C:
            if size == 1:                       # 16-bit pixel sent as two bytes, high first
                if self._half is None:
                    self._half = v & 0xFF
                    return
                v, self._half = (self._half << 8) | (v & 0xFF), None
            self._pixel(v & 0xFFFF)
            if self.on_update:
                self.on_update()
            return
        p = self.params
        p.append(v & 0xFF)
        if c == 0x2A and len(p) == 4:
            self.x0, self.x1 = min((p[0] << 8) | p[1], W - 1), min((p[2] << 8) | p[3], W - 1)
        elif c == 0x2B and len(p) == 4:
            self.y0, self.y1 = min((p[0] << 8) | p[1], H - 1), min((p[2] << 8) | p[3], H - 1)
        elif c == 0x36 and len(p) == 1:
            self.madctl = p[0]

    def _pixel(self, v):
        if self.x0 <= self.x <= self.x1 and self.y0 <= self.y <= self.y1:
            self.fb[self.y, self.x] = v
        self.pixels_written += 1
        self.x += 1
        if self.x > self.x1:
            self.x = self.x0
            self.y += 1
            if self.y > self.y1:
                self.y = self.y0

    def write_pixels(self, words):
        """A run of 16-bit pixels (numpy uint16 array), as the EXDMAC sends them."""
        if self.cmd not in (0x2C, 0x3C):
            return
        n = len(words)
        self.pixels_written += n
        w = self.x1 - self.x0 + 1
        h = self.y1 - self.y0 + 1
        i = 0
        while i < n and w > 0 and h > 0:
            run = min(n - i, self.x1 - self.x + 1)
            if self.x == self.x0 and n - i >= w:            # whole rows at once
                rows = min((n - i) // w, self.y1 - self.y + 1)
                self.fb[self.y:self.y + rows, self.x0:self.x1 + 1] = words[i:i + rows * w].reshape(rows, w)
                i += rows * w
                self.y += rows
            else:
                self.fb[self.y, self.x:self.x + run] = words[i:i + run]
                i += run
                self.x += run
                if self.x > self.x1:
                    self.x = self.x0
                    self.y += 1
            if self.y > self.y1:
                self.y = self.y0
        if self.on_update:
            self.on_update()

    # ---- picture ----------------------------------------------------------
    def rgb(self, raw=False):
        """HxWx3 uint8 picture of the glass.  With raw=False a panel that is asleep or switched
        off is black.

        The firmware initialises the controller with MADCTL.BGR set and display inversion on,
        and draws ordinary RGB565 (red in the top five bits) into its frame buffer, so the panel
        must be a normally-black type with BGR colour filters (usual for IPS ILI9342C modules).
        Colours are therefore shown as plain RGB565 in that state; clearing either flag has the
        effect it would have on such a panel."""
        f = self.fb.astype(np.uint32)
        hi, g, lo = (f >> 11) & 31, (f >> 5) & 63, f & 31
        r, b = (hi, lo) if self.madctl & 0x08 else (lo, hi)
        out = np.dstack(((r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31)).astype(np.uint8)
        if not self.inverted:
            out = 255 - out
        if not raw and (self.sleeping or not self.display_on):
            out[:] = 0
        return out

    def save(self, path, raw=False, scale=1):
        from PIL import Image
        im = Image.fromarray(self.rgb(raw), "RGB")
        if scale != 1:
            im = im.resize((W * scale, H * scale), Image.NEAREST)
        im.save(path)
