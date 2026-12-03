; FT5DR CW mod -- PROOF PATCH.  It only proves the build chain and two hook points; the real
; keyer replaces it.  Evidence for every address: docs/cw-mod/hooks.md.  Symbols starting fw_
; and cw_ram come from fw.ld.
;
;   cw_tick      hooked into vector 110 (TPU5 compare match A, every 5 ms): counts ticks
;   cw_key_back  hooked into the VFO screen's key table in place of the BACK handler:
;                BACK held for a second toggles a flag and asks the firmware for a beep
;
; Variables (RAM the firmware never touches; it clears FEE000-FF72FF at reset and at wake-up)

        .h8300sx

        .equ    cw_ticks, cw_ram + 0            ; long: 5 ms ticks since reset / wake-up
        .equ    cw_flag,  cw_ram + 4            ; byte: bit 0 toggled by a long BACK press
        .equ    cw_count, cw_ram + 5            ; byte: number of toggles (for the test)

        .equ    BEEP_ON,  0x04                  ; the F MENU key's beep (1302 Hz)
        .equ    BEEP_OFF, 0x0A                  ; the BACK key's beep (1042 Hz)

        .section .text.entry, "ax"

; ---------------------------------------------------------------------------------------------
; Interrupt context.  Entered straight from the vector: CCR and PC are on the stack (interrupt
; control mode 0), every register belongs to the interrupted code.  Leaves through the
; firmware's own handler, whose RTE restores CCR.  Uses 4 bytes of stack.
        .global cw_tick
cw_tick:
        mov.l   er4, @-er7
        mov.l   @cw_ticks:32, er4
        inc.l   #1, er4
        mov.l   er4, @cw_ticks:32
        mov.l   @er7+, er4
        jmp     @fw_tick_isr:24

; ---------------------------------------------------------------------------------------------
; Main-loop context.  Called by the dispatcher (jsr @er6 at 0x112B6) with er0 = the operating
; band's record, er4 = 0, the event in fw_key_event (9) and fw_key_flags bit 7 set for a long
; press.  Handlers may use every register except er0 and er7 freely.
        .global cw_key_back
cw_key_back:
        btst    #7, @fw_key_flags:32
        bne     1f
        jmp     @fw_key_back_vfo:24             ; short press: what the firmware did before
1:      mov.b   @cw_count:32, r4l
        inc.b   r4l
        mov.b   r4l, @cw_count:32
        mov.b   @cw_flag:32, r4l
        bnot    #0, r4l
        mov.b   r4l, @cw_flag:32
        mov.b   #BEEP_OFF, r4h
        btst    #0, r4l
        beq     2f
        mov.b   #BEEP_ON, r4h
2:      mov.b   r4h, @fw_beep_req:32
        mov.b   #0xFF, r4l
        mov.b   r4l, @fw_key_event:32           ; event consumed
        rts
