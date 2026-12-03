# FT5DR CW mod: assemble cw.S, link it into free flash, patch a COPY of the stock MAIN image.
# Run inside the dev shell:   nix develop -c make -C mods/cw        (then: make -C mods/cw test)
# The stock image is only read; everything written goes to build/ (git-ignored).

STOCK  = ../../ft5dr-firmware/firmware/FT5D_MAIN_v1.21.bin
OUT    = build/FT5D_MAIN_v1.21_cw.bin
BASE   = 0x080000
PREFIX = h8300-elf-
PYTHON = python3

all: $(OUT)

build:
	mkdir -p build

# The CPU type comes from the .h8300sx directive in the source.
build/cw.o: cw.S | build
	$(PREFIX)as -o $@ cw.S

build/cw.elf: build/cw.o cw.ld fw.ld
	$(PREFIX)ld -m h8300sxelf -T cw.ld -Map build/cw.map -o $@ build/cw.o

build/cw.bin: build/cw.elf
	$(PREFIX)objcopy -O binary -j .text $< $@

build/cw.sym: build/cw.elf
	$(PREFIX)nm $< > $@

$(OUT): build/cw.bin build/cw.sym hooks.txt patch.py $(STOCK)
	$(PYTHON) patch.py --stock $(STOCK) --blob build/cw.bin --at $(BASE) \
	    --hooks hooks.txt --symbols build/cw.sym --out $@

dis: build/cw.elf
	$(PREFIX)objdump -d $<

test: $(OUT)
	$(PYTHON) t_hooks.py

clean:
	rm -rf build

.PHONY: all dis test clean
