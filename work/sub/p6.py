p='sub/ft5dsub/lcd.py'
s=open(p).read()
old=s[s.index('    def rgb(self, raw=False):'):s.index('    def save(')]
new='''    def rgb(self, raw=False):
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

'''
s=s.replace(old,new)
open(p,'w').write(s)
