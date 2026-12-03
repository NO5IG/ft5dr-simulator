p='/home/grahamc/ft5dr/main/ft5dmain/machine.py'
s=open(p).read()
old='''    def _irq_sense(self, n):'''
new='''    def power_key(self, down):
        """The POWER switch.  Inferred from the firmware: pressing it pulls
        P1.3 / IRQ3 low (the falling edge wakes the CPU from software standby,
        handler 0x24CE) and raises PF6, which the wake-up handler wants to see
        high for 12 polls before it turns the radio on."""
        self.set_pin("1", 3, not down)
        self.set_pin("F", 6, down)
        self.irq_pin(3, not down)

    def _irq_sense(self, n):'''
assert s.count(old)==1
s=s.replace(old,new)
old='''        self.pins = {name: 0xFF for name in PORTS}
'''
new='''        self.pins = {name: 0xFF for name in PORTS}
        self.pins["F"] = 0xBF              # PF6: POWER switch, high while pressed
'''
assert s.count(old)==1
s=s.replace(old,new)
open(p,'w').write(s)
p='/home/grahamc/ft5dr/main/run_main.py'
s=open(p).read()
old='''m.run(min(1.0, secs)); state("boot")
if secs > 1:
    m.run(secs - 1); state("later")
'''
new='''m.run(0.5); state("reset")
if '--off' not in flags:
    m.power_key(True); m.run(1.5); m.power_key(False); state("power key")
m.run(secs); state("later")
'''
assert s.count(old)==1
s=s.replace(old,new)
s=s.replace('''        --fresh  start from a blank EEPROM instead of nvram.bin
''','''        --fresh  start from a blank EEPROM instead of nvram.bin
        --off    do not press the POWER key (the firmware stays in software standby)
''')
open(p,'w').write(s)
