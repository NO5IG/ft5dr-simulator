/* The mod's code goes into erased flash above the firmware (which ends at 0x7DA89). */
OUTPUT_FORMAT("elf32-h8300")
OUTPUT_ARCH(h8300sx)
INCLUDE fw.ld

PATCH_BASE = 0x080000;

MEMORY { patch (rx) : ORIGIN = 0x080000, LENGTH = 0x080000 }

SECTIONS
{
    .text PATCH_BASE : { *(.text.entry) *(.text*) *(.rodata*) *(.data*) } > patch
    /DISCARD/ : { *(.bss*) *(COMMON) }
}
