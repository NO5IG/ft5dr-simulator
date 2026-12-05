# FT5DR CW mod: assemble cw.S, link it into free flash, patch a COPY of the stock MAIN image.
# Run inside the dev shell:   nix develop -c make -C mods/cw        (then: make -C mods/cw test)
# The stock image is only read; everything written goes to build/ (git-ignored).
#
#   make                    build/FT5D_MAIN_v1.21_cw.bin       keyed tone on FM (F2A), 20 WPM, hang 7 dits
#   make CW_WPM=25 CW_HANG=5    other defaults (the dit is 1200 / CW_WPM ms, the hang CW_HANG dits)

CW_WPM  ?= 20
CW_HANG ?= 7

STOCK  = ../../ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin
B      = build
OUT    = $(B)/FT5D_MAIN_v1.21_cw.bin
BASE   = 0x080000
PREFIX = h8300-elf-
PYTHON = python3
CONFIG = CW_WPM=$(CW_WPM) CW_HANG=$(CW_HANG)

all: $(OUT)

$(B):
	mkdir -p $(B)

# Rebuild when the options change.
$(B)/config: FORCE | $(B)
	@echo "$(CONFIG)" | cmp -s - $@ || echo "$(CONFIG)" > $@

# The CPU type comes from the .h8300sx directive in the source.
$(B)/cw.o: cw.S $(B)/config | $(B)
	$(PREFIX)as --defsym CW_WPM=$(CW_WPM) --defsym CW_HANG=$(CW_HANG) -o $@ cw.S

$(B)/cw.elf: $(B)/cw.o cw.ld fw.ld
	$(PREFIX)ld -m h8300sxelf -T cw.ld -Map $(B)/cw.map -o $@ $(B)/cw.o

$(B)/cw.bin: $(B)/cw.elf chkbr.py
	$(PREFIX)objdump -d $< | $(PYTHON) chkbr.py
	$(PREFIX)objcopy -O binary -j .text $< $@

$(B)/cw.sym: $(B)/cw.elf
	$(PREFIX)nm $< > $@

$(OUT): $(B)/cw.bin $(B)/cw.sym hooks.txt patch.py $(STOCK)
	$(PYTHON) patch.py --stock $(STOCK) --blob $(B)/cw.bin --at $(BASE) \
	    --hooks hooks.txt --symbols $(B)/cw.sym --out $@

dis: $(B)/cw.elf
	$(PREFIX)objdump -d $<

# Everything: the stock-behaviour checks, the keyer tests, the Morse
# coder's self-test, and the simulator's own regression tests with the stock image.
test: all
	$(PYTHON) morse.py
	$(PYTHON) run_tests.py

clean:
	rm -rf build

FORCE:
.PHONY: all dis test clean FORCE
