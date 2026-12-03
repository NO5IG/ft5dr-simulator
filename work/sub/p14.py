p='sub/ft5dsub/link.py'
s=open(p).read()
a=s.index('# F1/00 (dual-band VFO screen) payload offsets')
b=s.index('class MainStub')
new='''# F1/00 (dual-band VFO screen) payload offsets that are understood (found by experiment, see
# README "display messages").  The band B block repeats the band A block 76 bytes later.
VFO_FIELDS = {
    "flags": 1,          # all message types: bit1 GPS on, bit2 P17, bit3/4 GPS options, bit6 reply wanted
    "operating_band": 3, # 00 = A is the large (operating) band; FF = B large, with a key-lock icon
    "icon_sd": 10,       # 01 = SD card icon in the status bar
    "icon_timer": 11,    # 01 = power/timer icon
    "icon_battery": 12,  # 01 = battery icon
    "a_layout": 26,      # non-zero: smaller frequency digits, TX/RX DG-ID stacked
    "a_freq": 74,        # 4 bytes packed BCD, 10 Hz units: 14 45 20 00 = 144.520 00 MHz
    "a_shift": 78,       # 01 = repeater shift "-" icon
    "a_mute": 80,        # FF = crossed-out marker left of the frequency
    "a_mode": 89,        # 0 DN, 1 DW(?), 3 VW, 4 FM, 5 AM, 6 WFM, 7..10 the same digital modes with the AMS bar
    "a_volume": 90,      # VOL bar length
    "a_smeter": 93,      # S-meter bar length
    "a_dgid_tx": 99,     # digits after "TX"
    "a_dgid_rx": 100,    # digits after "RX"
    "b_freq": 150, "b_mode": 165, "b_volume": 166, "b_smeter": 169, "b_dgid_tx": 175, "b_dgid_rx": 176,
}
MODES = {"DN": 0, "VW": 3, "FM": 4, "AM": 5, "WFM": 6}


def vfo_payload(a_hz=144_520_000, b_hz=433_000_000, a_mode="FM", b_mode="DN", a_s=0x14, b_s=0,
                a_vol=0x10, b_vol=0x10, extra=None):
    """Payload of an F1/00 message.  `extra` maps payload offsets to a byte or bytes."""
    p = bytearray(PAYLOAD_LEN)
    p[12] = 1
    p[74:78] = bcd(a_hz // 10)
    p[150:154] = bcd(b_hz // 10)
    p[89], p[165] = MODES.get(a_mode, a_mode), MODES.get(b_mode, b_mode)
    p[93], p[169] = a_s, b_s
    p[90], p[166] = a_vol, b_vol
    for k, v in (extra or {}).items():
        v = bytes((v,)) if isinstance(v, int) else bytes(v)
        p[k:k + len(v)] = v
    return bytes(p)


'''
s=s[:a]+new+s[b:]
open(p,'w').write(s)
