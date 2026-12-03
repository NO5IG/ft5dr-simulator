; FT5DR CW mod: a Morse keyer for the MAIN firmware (FT5D_MAIN_v1.21.bin).
;
; Evidence for every firmware address: docs/cw-mod/tx-side.md and docs/cw-mod/hooks.md.
; Description, state machines, RAM map, limits: mods/cw/README.md.  Symbols starting fw_ and
; the register names come from fw.ld.
;
; Build-time constants (make CW_WPM=.. CW_HANG=.. CW_MCW=..):
;   CW_WPM   default speed; the dit is 1200 / CW_WPM milliseconds (integer)
;   CW_HANG  transmit hang time after the last element, in dit lengths
;   CW_MCW   emission after power-on.  0: keyed unmodulated carrier (A1A).  1: carrier up for
;            the over, keyed 700 Hz tone on FM (F2A).  Both are in every image; BACK held +
;            A/B switches between them on the radio.
;
; Entry points (hooks.txt):
;   cw_tick      vector 110, TPU5 compare match A, now every 1 ms    interrupt
;   cw_ptt       PTT scanner, in place of the PF7 read at 0x1068E     main loop
;   cw_moni      MONI scanner, in place of the PF4 read at 0x10786    main loop
;   cw_sql       SQL scanner, in place of the PF5 test at 0x10A0A     main loop
;   cw_key_back  VFO key table entry 9 (BACK)                         main loop
;   cw_dial      vector 74, IRQ10 (DIAL encoder)                      interrupt
;   cw_key_ab    VFO key table entry 8 (A/B)                          main loop
;   cw_frame     top of the frame sender 0xBBAC                       main loop
;   cw_loop      main loop, in place of the DAC flush call at 0x2D36  main loop
;   cw_txflush   transmit start, in place of the flush call at 0x37102 main loop
;
; Division of work: the interrupt reads pins and RAM and writes only the mod's own bytes.
; Everything that touches hardware or firmware state (DAC shadows, synthesizer, timers,
; amplifier request) is done by cw_loop in the main loop.  Shared variables are single bytes.

        .h8300sx

; ---- build-time constants -------------------------------------------------------------------
        .ifndef CW_WPM
        .equ    CW_WPM, 20
        .endif
        .ifndef CW_HANG
        .equ    CW_HANG, 7
        .endif
        .ifndef CW_MCW
        .equ    CW_MCW, 0
        .endif
        .equ    DIT_MS, 1200 / CW_WPM
        .equ    HANG_MS, CW_HANG * DIT_MS
        .equ    DEBOUNCE, 3                     ; ms a key input must hold a new level
        .equ    ALIVE, 250                      ; ms without a main-loop pass before the keyer stops
        .equ    TICK_DIV, 5                     ; firmware tick = every fifth interrupt
        .equ    SIDETONE, 178                   ; TCORA word: 250000 / (2 * 179) = 698.3 Hz
        .equ    MCW_INC, 0x1B5A                 ; two-tone generator increment: 700 Hz * 65536 / 6552

        .equ    BEEP_OFF, 0x18                  ; mode announcements, see README ("Mode key")
        .equ    BEEP_STRAIGHT, 0x04
        .equ    BEEP_IAMBIC, 0x1A
        .equ    BEEP_A1A, 0x04                  ; emission: keyed carrier
        .equ    BEEP_F2A, 0x1A                  ; emission: keyed tone on FM
        .equ    AB_SWALLOW, 300                 ; ms after A/B is released in which its key event is dropped
        .equ    BEEP_SPEED, 0x04                ; speed changed by one or more WPM
        .equ    BEEP_REJECT, 0x1D               ; the firmware's "not accepted"
        .equ    WPM_MIN, 5                      ; 1200 / 5 = 240 ms still fits the dit byte
        .equ    WPM_MAX, 50
        .equ    BACK_UP, 20                     ; ms BACK must be up before a hold counts as released

; ---- variables: RAM the firmware never touches, zero after reset and wake-up ------------------
        .equ    cw_mode,   cw_ram + 0x00        ; 0 off, 1 straight, 2 iambic        (main writes)
        .equ    cw_vptt,   cw_ram + 0x01        ; 1: virtual PTT held                (tick writes)
        .equ    cw_state,  cw_ram + 0x02        ; session state S_...                (tick; main on mode change)
        .equ    cw_out,    cw_ram + 0x03        ; 1: delayed key is down             (tick writes)
        .equ    cw_onair,  cw_ram + 0x04        ; 1: cw_loop owns the transmitter    (main writes)
        .equ    cw_alive,  cw_ram + 0x05        ; ms until the keyer gives up on the main loop
        .equ    cw_div,    cw_ram + 0x06        ; interrupt divider 0..4
        .equ    cw_dit,    cw_ram + 0x07        ; dit length in ms (speed), 0 until first mode change
        .equ    cw_deb,    cw_ram + 0x08        ; debounced inputs: bit 0 dit / straight key, bit 1 dah
        .equ    cw_cnt0,   cw_ram + 0x09        ; debounce counters
        .equ    cw_cnt1,   cw_ram + 0x0A
        .equ    cw_kst,    cw_ram + 0x0B        ; iambic: 0 idle, 1 element, 2 space
        .equ    cw_klast,  cw_ram + 0x0C        ; iambic: element being sent, 1 dit, 2 dah
        .equ    cw_kmem,   cw_ram + 0x0D        ; iambic: latched opposite paddle (same bits as cw_deb)
        .equ    cw_quiet,  cw_ram + 0x0E        ; ms the undelayed key has been up, stops at 255
        .equ    cw_wr,     cw_ram + 0x0F        ; ring buffer write index
        .equ    cw_rd,     cw_ram + 0x10        ; ring buffer read index
        .equ    cw_saved,  cw_ram + 0x11        ; the firmware's own power-DAC value
        .equ    cw_tone,   cw_ram + 0x12        ; 1: sidetone (or MCW tone) running
        .equ    cw_scr4,   cw_ram + 0x13        ; SCR4 bits RIE | RE taken away for iambic mode
        .equ    cw_count,  cw_ram + 0x14        ; mode changes (for the tests)
        .equ    cw_sess,   cw_ram + 0x15        ; sessions that reached the air (for the tests)
        .equ    cw_ktim,   cw_ram + 0x16        ; word: iambic element / space timer, ms
        .equ    cw_hang,   cw_ram + 0x18        ; word: hang time, ms
        .equ    cw_hcnt,   cw_ram + 0x1A        ; word: ms the delayed key has been up
        .equ    cw_ticks,  cw_ram + 0x1C        ; long: 1 ms interrupts since reset / wake-up
        .equ    cw_tickl,  cw_ram + 0x1E        ; its low word
        .equ    cw_bk,     cw_ram + 0x20        ; BACK hold: bit 0 down, bit 1 long press seen, bit 2 used as a modifier
                                                ; A/B: bit 3 down, bit 4 acted on, bit 5 drop its next key event
        .equ    cw_dd,     cw_ram + 0x21        ; signed: DIAL clicks with BACK down, not yet applied (dial irq writes)
        .equ    cw_wpm,    cw_ram + 0x22        ; speed in WPM, 0 until first mode change
        .equ    cw_em,     cw_ram + 0x23        ; emission: 0 keyed carrier (A1A), 1 keyed tone on FM (F2A)
        .equ    cw_abt,    cw_ram + 0x26        ; word: cw_ticks (low word) when A/B last changed
        .equ    cw_bkt,    cw_ram + 0x24        ; word: cw_ticks (low word) when BACK was last seen down
        .equ    cw_buf,    cw_ram + 0x100       ; 256 bytes: key samples, 1 ms each

        .equ    S_IDLE, 0                       ; receiving, waiting for a key
        .equ    S_START, 1                      ; virtual PTT down, waiting for the firmware
        .equ    S_ON, 2                         ; on the air, key stream playing
        .equ    S_WAITUP, 3                     ; firmware refused or ended: PTT held until keys are up
        .equ    S_LOCK, 4                       ; PTT dropped, waiting for all keys up

        .section .text.entry, "ax"

; =============================================================================================
; Interrupt, every 1 ms (TPU5 TGRA changed from 20000 to 4000 counts).  Every fifth time the
; firmware's 5 ms handler runs (it clears the flag and executes RTE); otherwise this routine
; clears the flag itself.  Stack: 8 bytes of saved registers and up to two return addresses.
        .global cw_tick
cw_tick:
        mov.l   er4, @-er7
        mov.l   er5, @-er7
        mov.l   @cw_ticks:32, er4
        inc.l   #1, er4
        mov.l   er4, @cw_ticks:32
        mov.b   @cw_mode:32, r4l
        beq     1f:16
        bsr     keyer:16
1:      mov.b   @cw_div:32, r4l
        inc.b   r4l
        cmp.b   #TICK_DIV, r4l
        bcs     2f:16
        sub.b   r4l, r4l
        mov.b   r4l, @cw_div:32
        mov.l   @er7+, er5
        mov.l   @er7+, er4
        jmp     @fw_tick_isr:24
2:      mov.b   r4l, @cw_div:32
        bclr    #0, @TSR5:32
        mov.l   @er7+, er5
        mov.l   @er7+, er4
        rte

; ---------------------------------------------------------------------------------------------
; The keyer proper.  Interrupt context, may use er4 and er5.  CW mode is on.
keyer:
        mov.b   @cw_alive:32, r4l
        bne     1f:16
        ; No main loop: the radio is switching off or is off, or runs one of its other loops.
        ; Once: take back what cw_loop cannot any more (amplifier request, tone).  Then nothing.
        mov.b   @cw_state:32, r4l
        cmp.b   #S_LOCK, r4l
        beq     0f:16
        mov.b   @cw_onair:32, r4l
        beq     9f:16
        bset    #7, @fw_amp_req:32
        mov.b   @cw_em:32, r4l
        bne     8f:16
        bclr    #2, @fw_amp_req:32
        bra     9f:16
8:      bclr    #3, @fw_amp_req:32
9:      mov.b   @cw_tone:32, r4l
        beq     0f:16
        sub.b   r4l, r4l
        mov.b   r4l, @cw_tone:32
        mov.b   @cw_em:32, r4l
        bne     7f:16
        mov.b   @TCSR_3:32, r4l
        and.b   #0xF0, r4l
        mov.b   r4l, @TCSR_3:32
        bra     0f:16
7:      bclr    #2, @fw_tone_flags:32
0:      jmp     @to_lock
1:      dec.b   r4l
        mov.b   r4l, @cw_alive:32

        ; raw inputs -> r5l: bit 0 dit / straight key, bit 1 dah
        mov.b   @PORTF:32, r4h
        sub.b   r5l, r5l
        btst    #7, r4h                         ; PTT line, high = closed
        beq     2f:16
        bset    #0, r5l
2:      btst    #1, @cw_mode:32
        beq     debounce:16
        btst    #4, r4h                         ; MONI, low = pressed: dit
        bne     3f:16
        bset    #0, r5l
3:      btst    #5, r4h                         ; SQL, low = pressed: dah
        bne     4f:16
        bset    #1, r5l
4:      btst    #1, @PORT6:32                   ; RxD4 pin, low = closed: dah
        bne     debounce:16
        bset    #1, r5l

        ; an input changes only after DEBOUNCE consecutive samples at the new level
debounce:
        mov.b   @cw_deb:32, r5h
        mov.b   r5l, r4l
        xor.b   r5h, r4l                        ; bits that differ from the debounced state
        btst    #0, r4l
        beq     1f:16
        mov.b   @cw_cnt0:32, r4h
        inc.b   r4h
        cmp.b   #DEBOUNCE, r4h
        bcs     2f:16
        bnot    #0, r5h
1:      sub.b   r4h, r4h
2:      mov.b   r4h, @cw_cnt0:32
        btst    #1, r4l
        beq     3f:16
        mov.b   @cw_cnt1:32, r4h
        inc.b   r4h
        cmp.b   #DEBOUNCE, r4h
        bcs     4f:16
        bnot    #1, r5h
3:      sub.b   r4h, r4h
4:      mov.b   r4h, @cw_cnt1:32
        mov.b   r5h, @cw_deb:32                 ; r5h = keys from here on

        mov.b   @cw_state:32, r4l
        cmp.b   #S_LOCK, r4l
        beq     s_lock:16
        cmp.b   #S_WAITUP, r4l
        beq     s_waitup:16
        cmp.b   #S_IDLE, r4l
        bne     s_run:16

        ; ---- idle: a key starts a session, if the firmware is ready for a PTT press
        mov.b   r5h, r5h
        beq     k_ret:16
        mov.b   @cw_onair:32, r4l               ; the last session is still being released
        bne     k_ret:16
        mov.b   @fw_ptt_state:32, r4l
        cmp.b   #1, r4l
        bne     k_ret:16
        mov.b   @fw_tx:32, r4l                  ; something else is transmitting, or was refused
        bne     to_lock:16
        mov.b   @fw_tx_auto:32, r4l             ; a firmware-initiated transmission is pending
        bne     to_lock:16
        bsr     cw_digital:16
        bne     to_lock:16
        sub.b   r4l, r4l
        mov.b   r4l, @cw_wr:32
        mov.b   r4l, @cw_rd:32
        mov.b   r4l, @cw_quiet:32
        mov.b   r4l, @cw_kst:32
        mov.b   r4l, @cw_kmem:32
        mov.w   #0, r4
        mov.w   r4, @cw_hcnt:32
        mov.b   #1, r4l
        mov.b   r4l, @cw_out:32                 ; every session starts with the key down
        mov.b   r4l, @cw_vptt:32
        mov.b   #S_START, r4l
        mov.b   r4l, @cw_state:32

        ; ---- start / on: run the keyer, queue its output
s_run:  btst    #1, @cw_mode:32
        bne     iambic:16
        mov.b   r5h, r5l
        and.b   #1, r5l
queue:  sub.l   er4, er4                        ; r5l = key now (0 / 1)
        mov.b   @cw_wr:32, r4l
        mov.b   r5l, @(cw_buf:32, er4)
        inc.b   r4l
        mov.b   r4l, @cw_wr:32
        mov.b   r5l, r5l
        beq     1f:16
        sub.b   r4h, r4h
        bra     2f:16
1:      mov.b   @cw_quiet:32, r4h
        cmp.b   #255, r4h
        beq     3f:16
        inc.b   r4h
2:      mov.b   r4h, @cw_quiet:32
3:      mov.b   @cw_state:32, r4h
        cmp.b   #S_ON, r4h
        beq     s_on:16

        ; start: wait for cw_loop to find the firmware on the air
        mov.b   @cw_rd:32, r4h
        cmp.b   r4h, r4l
        beq     to_lock:16                         ; 256 ms and no transmitter (key lock, lock-out, ...)
        mov.b   @cw_onair:32, r4l
        bne     5f:16
        mov.b   @fw_tx:32, r4l
        cmp.b   #2, r4l
        beq     to_waitup:16                       ; refused: TX inhibit
        cmp.b   #1, r4l
        bne     k_ret:16
        bsr     cw_digital:16                      ; the press handler chose a digital mode (AMS)
        bne     to_lock:16
k_ret:  rts
5:      mov.b   #S_ON, r4l
        mov.b   r4l, @cw_state:32
        mov.b   @cw_rd:32, r4l                  ; the carrier has been up since cw_loop found the
        inc.b   r4l                             ; firmware on the air, which the firmware's timers
        mov.b   r4l, @cw_rd:32                  ; place just after a tick: that was sample 0

        ; on the air: play the queue, one sample per ms
s_on:   mov.b   @cw_onair:32, r4l
        beq     to_waitup:16                       ; the firmware ended the transmission (TOT, ...)
        sub.l   er4, er4
        mov.b   @cw_rd:32, r4l
        mov.b   @(cw_buf:32, er4), r5l
        inc.b   r4l
        mov.b   r4l, @cw_rd:32
        mov.b   r5l, @cw_out:32
        beq     1f:16
        mov.w   #0, r4
        mov.w   r4, @cw_hcnt:32
        rts
1:      mov.w   @cw_hcnt:32, r4
        inc.w   #1, r4
        mov.w   r4, @cw_hcnt:32
        mov.w   @cw_hang:32, r5
        cmp.w   r5, r4
        bcs     k_ret:16
        mov.b   @cw_wr:32, r4l                  ; queue drained?  key up for at least its length
        mov.b   @cw_rd:32, r4h
        sub.b   r4h, r4l
        mov.b   @cw_quiet:32, r4h
        cmp.b   r4l, r4h
        bcs     k_ret:16
        sub.b   r4l, r4l                        ; hang time over: release, back to receive
        mov.b   r4l, @cw_vptt:32
        bra     to_state:16

s_waitup:
        mov.b   r5h, r5h
        bne     to_waitup:16                       ; (keeps the keyer reset)
        ; fall through: keys are up, release the virtual PTT
to_lock:
        sub.b   r4l, r4l
        mov.b   r4l, @cw_vptt:32
        mov.b   #S_LOCK, r4l
        bra     to_state:16
to_waitup:
        mov.b   #S_WAITUP, r4l
to_state:
        mov.b   r4l, @cw_state:32
        sub.b   r4l, r4l
        mov.b   r4l, @cw_out:32
        mov.b   r4l, @cw_kst:32
        mov.b   r4l, @cw_kmem:32
        rts

s_lock: mov.b   r5h, r5h
        bne     k_ret:16
        sub.b   r4l, r4l                        ; S_IDLE
        bra     to_state:16

; ---------------------------------------------------------------------------------------------
; Iambic keyer, mode B.  r5h = paddles (bit 0 dit, bit 1 dah); leaves the key in r5l.
; While an element or its space runs, the opposite paddle is latched; after the space the
; latched opposite element is sent, else the same element again if its paddle is still closed.
iambic:
        mov.b   @cw_kst:32, r4l
        beq     ki_idle:16
        mov.b   @cw_klast:32, r4h
        xor.b   #3, r4h                         ; the opposite paddle's bit
        and.b   r5h, r4h
        mov.b   @cw_kmem:32, r5l
        or.b    r4h, r5l
        mov.b   r5l, @cw_kmem:32
        mov.w   @cw_ktim:32, e4
        dec.w   #1, e4
        mov.w   e4, @cw_ktim:32
        beq     1f:16
        sub.b   r5l, r5l                        ; still running: key down in an element
        cmp.b   #1, r4l
        bne     queue:16
        mov.b   #1, r5l
        bra     queue:16
1:      cmp.b   #1, r4l
        bne     2f:16
        mov.b   #2, r4l                         ; element over: one dit of space
        mov.b   r4l, @cw_kst:32
        sub.w   r4, r4
        mov.b   @cw_dit:32, r4l
        mov.w   r4, @cw_ktim:32
        sub.b   r5l, r5l
        bra     queue:16
2:      mov.b   @cw_klast:32, r4h               ; space over: what next?
        mov.b   r4h, r4l
        xor.b   #3, r4h
        and.b   r5l, r4h                        ; r5l is still cw_kmem
        bne     ki_start:16                        ; the latched opposite element
        mov.b   r4l, r4h
        and.b   r5h, r4l
        bne     ki_start:16                        ; the same again
        sub.b   r4l, r4l
        mov.b   r4l, @cw_kst:32
        sub.b   r5l, r5l
        bra     queue:16
ki_idle:
        mov.b   #1, r4h
        btst    #0, r5h
        bne     ki_start:16
        mov.b   #2, r4h
        btst    #1, r5h
        bne     ki_start:16
        sub.b   r5l, r5l
        bra     queue:16
ki_start:                                       ; r4h = 1 dit, 2 dah
        mov.b   r4h, @cw_klast:32
        sub.b   r4l, r4l
        mov.b   r4l, @cw_kmem:32
        mov.b   #1, r4l
        mov.b   r4l, @cw_kst:32
        sub.w   e4, e4
        mov.b   @cw_dit:32, r5l
        extu.w  r5
        mov.w   r5, e4
        cmp.b   #2, r4h
        bne     1f:16
        add.w   r5, e4
        add.w   r5, e4
1:      mov.w   e4, @cw_ktim:32
        mov.b   @cw_deb:32, r5h
        mov.b   #1, r5l
        jmp     @queue

; ---------------------------------------------------------------------------------------------
; The firmware's "digital mode" predicate for the operating band (inlined in the firmware at
; 0x23FF8-0x2402A).  Returns Z clear (and r4l = 1) when digital.  Uses r4l only; any context.
cw_digital:
        btst    #6, @fw_opband:32
        beq     1f:16
        mov.b   @fw_mode_b:32, r4l
        bra     2f:16
1:      mov.b   @fw_mode_a:32, r4l
2:      beq     5f:16                              ; 0: analogue
        cmp.b   #1, r4l
        beq     4f:16                              ; 1: digital
        btst    #6, @fw_opband:32               ; 2: AMS, digital when the chosen mode is below 4
        beq     3f:16
        mov.b   @fw_ams_b:32, r4l
        bra     33f:16
3:      mov.b   @fw_ams_a:32, r4l
33:     cmp.b   #4, r4l
        bcc     5f:16
4:      mov.b   #1, r4l
        rts
5:      sub.b   r4l, r4l
        rts

; =============================================================================================
; PTT scanner hook (jsr in place of "mov.b @PORTF,r2l / and.b #0x80,r2l" at 0x1068E).
; Returns r2l = 0x80 (pressed) or 0.  With CW off this is the pin, as before; with CW on the
; pin is a key and the firmware sees the keyer's virtual PTT.
        .global cw_ptt
cw_ptt: mov.b   @cw_mode:32, r2l
        bne     1f:16
        mov.b   @PORTF:32, r2l
        and.b   #0x80, r2l
        rts
1:      mov.b   @cw_vptt:32, r2l
        beq     2f:16
        mov.b   #0x80, r2l
2:      rts

; MONI scanner hook (jsr in place of "mov.b @PORTF,r2l / and.b #0x10,r2l" at 0x10786).
; r2l = 0x10 means not pressed.  In iambic mode MONI is a paddle and never pressed.
        .global cw_moni
cw_moni:
        mov.b   @PORTF:32, r2l
        and.b   #0x10, r2l
        btst    #1, @cw_mode:32
        beq     1f:16
        mov.b   #0x10, r2l
1:      rts

; SQL scanner hook (jsr in place of "btst #5,@PORTF" at 0x10A0A; the next instruction is a
; bne taken:16 when the key is NOT pressed).  In iambic mode: Z clear.  Uses no register.
        .global cw_sql
cw_sql: btst    #1, @cw_mode:32
        beq     1f:16
        rts                                     ; Z clear: not pressed
1:      btst    #5, @PORTF:32
        rts

; =============================================================================================
; Screen frame hook (jsr + nop in place of "mov.w @0xff3d72:32,r2" at the top of 0xBBAC, which
; checksums and sends the frame MAIN built at fw_frame).  While CW is on, the operating band's
; mode label on the dual-band VFO screen (frame F1 00) is blanked: SUB has no "CW" icon, and
; "FM" would be wrong.  r2 and r4 are loaded by the firmware right after; the beq that follows
; needs the flags of the mov.w.
        .global cw_frame
cw_frame:
        mov.b   @cw_mode:32, r4l
        beq     1f:16
        mov.w   @fw_frame:32, r4
        cmp.w   #0xF100, r4
        bne     1f:16
        mov.w   @fw_frame_len:32, r2
        cmp.w   #180, r2                        ; long enough to hold both labels
        bcs     1f:16
        mov.b   #0xFF, r4l                      ; an icon number SUB draws nothing for
        btst    #6, @fw_opband:32
        bne     2f:16
        mov.b   r4l, @fw_frame_mode_a:32
        bra     1f:16
2:      mov.b   r4l, @fw_frame_mode_b:32
1:      mov.w   @fw_frame_len:32, r2
        rts

; =============================================================================================
; BACK key on the VFO screen.  Called by the dispatcher with er0 = the operating band's record,
; the event (9) in fw_key_event and fw_key_flags bit 7 set for a long press (which the firmware
; reports after one second, with the key still down, and then nothing on release).  May use
; every register except er0 and er7.
;   short press                 what the firmware did before
;   long press                  noted in cw_bk; the mode steps when the key is released (cw_back)
;   either, after DIAL turned   nothing: that hold was a speed adjustment
        .global cw_key_back
cw_key_back:
        btst    #2, @cw_bk:32
        bne     kb_ignore:16
        btst    #7, @fw_key_flags:32
        bne     1f:16
        jmp     @fw_key_back_vfo:24
1:      btst    #0, @cw_bk:32
        beq     2f:16
        bset    #1, @cw_bk:32
kb_ignore:
        jmp     @fw_key_ignore:24               ; no beep, event consumed
2:      bsr     cw_step:16                      ; already released (cw_back has seen it): step now
        mov.b   #0xFF, r4l
        mov.b   r4l, @fw_key_event:32           ; event consumed
        rts

; ---------------------------------------------------------------------------------------------
; Step the mode: OFF -> STRAIGHT -> IAMBIC -> OFF, with the announcing beep, or the reject beep
; when the change is refused.  Main loop.  Uses r4, r5, r6l.
cw_step:
        mov.b   @fw_tx:32, r4l
        bne     kb_reject:16
        mov.b   @cw_mode:32, r5l                ; r5l = old mode, r5h = new mode
        mov.b   r5l, r5h
        inc.b   r5h
        cmp.b   #3, r5h
        bcs     2f:16
        sub.b   r5h, r5h
2:      mov.b   r5h, r5h
        beq     3f:16
        bsr     cw_digital:16                      ; no CW on a band in digital mode
        beq     3f:16
        mov.b   r5l, r5l
        beq     kb_reject:16                       ; was off: stays off
        sub.b   r5h, r5h                        ; was on: goes off
3:      cmp.b   #2, r5l
        beq     4f:16
        cmp.b   #2, r5h
        bne     5f:16
4:      mov.b   @PORTF:32, r4l                  ; into or out of iambic: MONI and SQL must be up,
        and.b   #0x30, r4l                      ; so the firmware's key states are not left "pressed"
        cmp.b   #0x30, r4l
        bne     kb_reject:16
5:      stc     ccr, r6l
        orc     #0x80, ccr                      ; the tick must not see half of this
        cmp.b   #2, r5l
        bne     6f:16
        mov.b   @SCR4:32, r4l                   ; leaving iambic: DATA-jack receiver back on
        mov.b   @cw_scr4:32, r4h
        or.b    r4h, r4l
        mov.b   r4l, @SCR4:32
6:      cmp.b   #2, r5h
        bne     7f:16
        mov.b   @SCR4:32, r4l                   ; entering iambic: RxD4 is a paddle, a closed
        mov.b   r4l, r4h                        ; contact would be a continuous break
        and.b   #0x50, r4h                      ; RIE | RE
        mov.b   r4h, @cw_scr4:32
        and.b   #0xAF, r4l
        mov.b   r4l, @SCR4:32
7:      mov.b   r5h, @cw_mode:32
        sub.b   r4l, r4l
        mov.b   r4l, @cw_vptt:32
        mov.b   r4l, @cw_out:32
        mov.b   r4l, @cw_kst:32
        mov.b   r4l, @cw_kmem:32
        mov.b   #S_LOCK, r4l                    ; nothing is keyed until every key has been up
        mov.b   r4l, @cw_state:32
        mov.b   #ALIVE, r4l
        mov.b   r4l, @cw_alive:32
        mov.b   @cw_dit:32, r4l
        bne     8f:16
        mov.b   #DIT_MS, r4l                    ; first use since power-on: default speed and hang
        mov.b   r4l, @cw_dit:32
        mov.b   #CW_WPM, r4l
        mov.b   r4l, @cw_wpm:32
        mov.b   #CW_MCW, r4l
        mov.b   r4l, @cw_em:32
        mov.w   #HANG_MS, r4
        mov.w   r4, @cw_hang:32
8:      mov.b   @fw_ptt_state:32, r4l           ; a PTT / key held across the change does nothing
        cmp.b   #1, r4l                         ; until released (scanner state 0)
        bne     9f:16
        sub.b   r4l, r4l
        mov.b   r4l, @fw_ptt_state:32
9:      ldc     r6l, ccr
        mov.b   @cw_count:32, r4l
        inc.b   r4l
        mov.b   r4l, @cw_count:32
        mov.b   #BEEP_OFF, r4l
        mov.b   r5h, r5h
        beq     10f:16
        mov.b   #BEEP_STRAIGHT, r4l
        cmp.b   #1, r5h
        beq     10f:16
        mov.b   #BEEP_IAMBIC, r4l
10:     mov.b   r4l, @fw_beep_req:32
        bset    #1, @fw_disp_dirty:32
        rts
kb_reject:
        mov.b   #BEEP_REJECT, r4l
        mov.b   r4l, @fw_beep_req:32
        rts

; ---------------------------------------------------------------------------------------------
; BACK hold and speed, every main-loop pass (from cw_loop).  Uses r1, r2, r3, r6l.
;   BACK down (edge)            a new hold: flags cleared
;   BACK up for BACK_UP ms      the hold is over; after a long press without DIAL: step the mode
;   cw_dd not zero              DIAL clicks collected by cw_dial: change the speed
cw_back:
        mov.b   @cw_bk:32, r1l
        btst    #0, @PORTD:32
        bne     2f:16
        mov.w   @cw_tickl:32, r2
        mov.w   r2, @cw_bkt:32
        btst    #0, r1l
        bne     b_speed:16
        mov.b   #1, r1l
        mov.b   r1l, @cw_bk:32
        bra     b_speed:16
2:      btst    #0, r1l
        beq     b_speed:16
        mov.w   @cw_tickl:32, r2
        mov.w   @cw_bkt:32, r3
        sub.w   r3, r2
        cmp.w   #BACK_UP, r2
        bcs     b_speed:16
        bclr    #0, @cw_bk:32                   ; bit 2 stays for the short-press event, if one comes
        btst    #1, r1l
        beq     b_speed:16
        bclr    #1, @cw_bk:32
        btst    #2, r1l
        bne     b_speed:16
        mov.l   er4, @-er7
        mov.l   er5, @-er7
        bsr     cw_step:16
        mov.l   @er7+, er5
        mov.l   @er7+, er4
        ; ---- A/B: with BACK down and CW on, a press switches the emission.  The firmware's key
        ; scanner sees nothing while two keys are down; if BACK goes up first it may report the
        ; A/B press after all, and cw_key_ab drops that event (bit 5).
b_speed:
        mov.b   @cw_bk:32, r1l
        btst    #5, @PORTD:32                   ; A/B, low = pressed
        bne     ab_up:16
        btst    #3, r1l
        bne     1f:16
        bset    #3, @cw_bk:32                   ; just pressed: time it
        mov.w   @cw_tickl:32, r2
        mov.w   r2, @cw_abt:32
        bra     b_spd:16
1:      btst    #4, r1l
        bne     b_spd:16                           ; this press has been acted on
        mov.w   @cw_tickl:32, r2
        mov.w   @cw_abt:32, r3
        sub.w   r3, r2
        cmp.w   #BACK_UP, r2                    ; (the same 20 ms as BACK's release)
        bcs     b_spd:16
        bset    #4, @cw_bk:32
        btst    #0, r1l
        beq     b_spd:16                           ; BACK is not down: the firmware's business
        mov.b   @cw_mode:32, r1h
        beq     b_spd:16                           ; CW off: nothing
        bset    #2, @cw_bk:32                   ; this BACK hold is a modifier, not a mode step
        bset    #5, @cw_bk:32
        mov.b   #BEEP_REJECT, r1h
        mov.b   @fw_tx:32, r2l                  ; not while anything is on the air or starting
        bne     2f:16
        mov.b   @cw_vptt:32, r2l
        bne     2f:16
        mov.b   @cw_onair:32, r2l
        bne     2f:16
        mov.b   @cw_em:32, r2l
        xor.b   #1, r2l
        mov.b   r2l, @cw_em:32
        mov.b   #BEEP_A1A, r1h
        mov.b   r2l, r2l
        beq     2f:16
        mov.b   #BEEP_F2A, r1h
2:      mov.b   r1h, @fw_beep_req:32
        bra     b_spd:16
ab_up:  btst    #3, r1l
        beq     3f:16
        bclr    #3, @cw_bk:32                   ; just released: time it
        bclr    #4, @cw_bk:32
        mov.w   @cw_tickl:32, r2
        mov.w   r2, @cw_abt:32
        bra     b_spd:16
3:      btst    #5, r1l
        beq     b_spd:16
        btst    #0, r1l
        bne     b_spd:16                           ; BACK still down: the event may yet come
        mov.w   @cw_tickl:32, r2
        mov.w   @cw_abt:32, r3
        sub.w   r3, r2
        cmp.w   #AB_SWALLOW, r2
        bcs     b_spd:16
        bclr    #5, @cw_bk:32                   ; both keys up and no event came: forget it
b_spd:  mov.b   @cw_dd:32, r1l
        beq     b_ret:16
        stc     ccr, r6l
        orc     #0x80, ccr
        mov.b   @cw_dd:32, r1l
        sub.b   r1h, r1h
        mov.b   r1h, @cw_dd:32
        ldc     r6l, ccr
        mov.b   @cw_wpm:32, r1h
        beq     b_ret:16
        mov.b   r1h, r2h                        ; r2h = old speed
        add.b   r1l, r1h
        cmp.b   #WPM_MIN, r1h
        bge     3f:16
        mov.b   #WPM_MIN, r1h
3:      cmp.b   #WPM_MAX, r1h
        ble     4f:16
        mov.b   #WPM_MAX, r1h
4:      mov.b   #BEEP_REJECT, r1l               ; already at the limit
        cmp.b   r2h, r1h
        beq     5f:16
        mov.b   r1h, @cw_wpm:32
        mov.w   #1200, r2
        divxu.b r1h, r2                         ; r2l = dit in ms
        mov.b   r2l, r3l
        mov.b   #CW_HANG, r1l
        mulxu.b r1l, r3                         ; r3 = hang in ms
        stc     ccr, r6l
        orc     #0x80, ccr
        mov.b   r2l, @cw_dit:32
        mov.w   r3, @cw_hang:32
        ldc     r6l, ccr
        mov.b   #BEEP_SPEED, r1l
5:      mov.b   r1l, @fw_beep_req:32
b_ret:  rts

; =============================================================================================
; A/B key on the VFO screen (key table entry 8).  The firmware's own handler, except for the one
; event that belongs to a press cw_back has already used with BACK to switch the emission.
        .global cw_key_ab
cw_key_ab:
        btst    #5, @cw_bk:32
        bne     1f:16
        jmp     @fw_key_ab_vfo:24
1:      bclr    #5, @cw_bk:32
        jmp     @fw_key_ignore:24

; =============================================================================================
; Interrupt: IRQ10, one edge of the DIAL encoder (vector 74, was the firmware's handler).  With
; CW on and BACK held the click changes the keyer speed instead of the frequency: this does what
; the firmware's handler does (acknowledge, read phase B on PF1, wait for the other edge next)
; but counts the click in cw_dd instead of posting the firmware's dial event.
        .global cw_dial
cw_dial:
        btst    #0, @PORTD:32                   ; BACK, low = pressed
        bne     1f:16
        mov.w   r4, @-er7
        mov.b   @cw_mode:32, r4l
        bne     2f:16
        mov.w   @er7+, r4
1:      jmp     @fw_dial_isr:24
2:      mov.w   @ISR:32, r4
        bclr    #2, r4h                         ; IRQ10F
        mov.w   r4, @ISR:32
        mov.b   @PORTF:32, r4l
        btst    #1, @fw_enc_edge:32
        bne     3f:16
        btst    #1, r4l
        beq     5f:16
        bra     4f:16
3:      btst    #1, r4l
        bne     5f:16
4:      mov.b   @cw_dd:32, r4l                  ; the firmware's event 0x80: frequency up, faster
        inc.b   r4l
        bra     6f:16
5:      mov.b   @cw_dd:32, r4l                  ; the firmware's event 0x81: frequency down, slower
        dec.b   r4l
6:      mov.b   r4l, @cw_dd:32
        bset    #2, @cw_bk:32
        mov.w   @ISCRH:32, r4
        bnot    #5, r4l
        bnot    #4, r4l
        mov.w   r4, @ISCRH:32
        bnot    #1, @fw_enc_edge:32
        mov.w   @er7+, r4
        rte

; =============================================================================================
; Transmit start: in place of "jsr @0x35d8" at 0x37102, the flush with which the firmware sends
; the microphone gain and then raises the power DAC.  A session of the keyer transmits with
; the microphone muted from the first moment.  r1l is destroyed by the flush anyway.
        .global cw_txflush
cw_txflush:
        mov.b   @cw_vptt:32, r1l
        beq     1f:16
        sub.b   r1l, r1l
        mov.b   r1l, @fw_dac_mic:32
1:      jmp     @fw_dac_flush:24

; =============================================================================================
; Main loop, every pass, in place of "jsr @0x35d8" at 0x2D36 (just before the DAC flush, so a
; store to a DAC shadow goes out in the same pass).  Ends in the flush.  er1, r2, er3 and r6l
; are free here (the flush destroys er1, r2, r6l); er4 is saved.
        .global cw_loop
cw_loop:
        mov.b   #ALIVE, r1l
        mov.b   r1l, @cw_alive:32
        bsr     cw_back:16
        mov.b   @cw_onair:32, r1l
        bne     l_held:16
        mov.b   @cw_vptt:32, r1l
        beq     l_out:16
        mov.b   @fw_tx:32, r1l
        cmp.b   #1, r1l
        bne     l_out:16
        mov.b   @fw_tx_state:32, r1l
        cmp.b   #2, r1l
        bne     l_out:16
        mov.b   @cw_state:32, r1l
        cmp.b   #S_START, r1l
        bne     l_out:16

        ; first pass on the air in a session the keyer started
        mov.l   er4, @-er7
        mov.b   @cw_em:32, r4l                  ; F2A: the transmitter stays as the firmware set it up (FM, sub-tone)
        bne     l_first:16
        mov.b   #0xFF, r4l                      ; one synthesizer word: R8 with FSK_EN clear
        mov.b   r4l, @PEDDR:32
        bclr    #2, @PEDR:32
        bclr    #3, @PEDR:32
        mov.b   #7, r1l                         ; PLL A
        mov.b   #8, r2l                         ; R8
        mov.w   @fw_r8_base:32, r3
        bclr    #2, r3h                         ; FSK_EN, bit 10
        jsr     @fw_pll_word:24
        mov.b   #0xF3, r4l
        mov.b   r4l, @PEDDR:32
        bclr    #7, @fw_tone_flags:32           ; CTCSS off, as the release handler does
        jsr     @fw_tone_stop:24
        mov.b   #0x7F, r4l
        mov.b   r4l, @DADR1:32
        sub.b   r4l, r4l
        mov.b   r4l, @fw_dac_tone0:32
        mov.b   r4l, @fw_dac_tone4:32
        jsr     @fw_dcs_stop:24                 ; DCS off
l_first:
        mov.b   @fw_dac_power:32, r4l
        mov.b   r4l, @cw_saved:32
        mov.b   @cw_sess:32, r4l
        inc.b   r4l
        mov.b   r4l, @cw_sess:32
        mov.b   #1, r4l
        mov.b   r4l, @cw_onair:32
        bra     l_gate:16

l_held: mov.l   er4, @-er7
        mov.b   @fw_tx:32, r1l
        cmp.b   #1, r1l
        bne     l_leave:16
        mov.b   @fw_tx_state:32, r1l
        cmp.b   #2, r1l
        beq     l_gate:16
        cmp.b   #3, r1l                         ; "unlocked", may come back
        bne     l_leave:16

l_gate: sub.b   r4l, r4l
        mov.b   r4l, @fw_dac_mic:32             ; microphone muted
        mov.b   @cw_out:32, r4h                 ; r4h = key
        mov.b   @cw_em:32, r4l
        bne     g_f2a:16
        mov.b   @fw_dac_power:32, r4l           ; follow the firmware's own power value
        beq     1f:16
        mov.b   r4l, @cw_saved:32
1:      mov.b   @cw_saved:32, r4l
        mov.b   r4h, r4h
        bne     2f:16
        sub.b   r4l, r4l                        ; key up: no carrier
2:      mov.b   r4l, @fw_dac_power:32
        mov.b   @cw_tone:32, r4l
        cmp.b   r4h, r4l
        beq     l_done:16
        mov.b   @fw_beep_req:32, r4l            ; a firmware beep has the timer: leave it alone
        bne     l_done:16
        mov.b   @fw_beep_state:32, r4l
        bne     l_done:16
        mov.b   r4h, @cw_tone:32
        beq     3f:16
        bset    #7, @fw_amp_req:32              ; speaker amplifier on for the session
        bset    #2, @fw_amp_req:32
        mov.w   #SIDETONE, r4
        mov.w   r4, @TCORA_2:32
        mov.w   #0, r4
        mov.w   r4, @TCNT_2:32
        mov.b   @TCSR_3:32, r4l
        or.b    #3, r4l                         ; TMO3 toggles on compare match A
        mov.b   r4l, @TCSR_3:32
        bra     l_done:16
3:      mov.b   @TCSR_3:32, r4l
        and.b   #0xF0, r4l
        mov.b   r4l, @TCSR_3:32
        bra     l_done:16
g_f2a:  mov.b   @cw_tone:32, r4l
        cmp.b   r4h, r4l
        beq     l_done:16
        mov.b   r4h, @cw_tone:32
        beq     3f:16
        mov.w   #MCW_INC, r4                    ; both halves of the two-tone generator: one tone
        mov.w   r4, @fw_tone_inc1:32
        mov.w   r4, @fw_tone_inc2:32
        mov.w   #0, r4
        mov.w   r4, @fw_tone_ph1:32
        mov.w   r4, @fw_tone_ph2:32
        bset    #2, @fw_tone_flags:32
        jsr     @fw_tone_start:24
        bset    #7, @fw_amp_req:32              ; the tone is its own sidetone
        bset    #3, @fw_amp_req:32
        bra     l_done:16
3:      jsr     @fw_dtmf_stop:24
l_done: mov.l   @er7+, er4
l_out:  jmp     @fw_dac_flush:24

        ; the transmission is over (the keyer's hang time, or the firmware ended it)
l_leave:
        sub.b   r4l, r4l
        mov.b   r4l, @cw_onair:32
        mov.b   @cw_tone:32, r4h
        mov.b   r4l, @cw_tone:32
        mov.b   @cw_em:32, r4l
        bne     lv_f2a:16
        mov.b   @fw_beep_req:32, r4l
        bne     l_done:16
        mov.b   @fw_beep_state:32, r4l
        bne     l_done:16
        mov.b   r4h, r4h
        beq     1f:16
        mov.b   @TCSR_3:32, r4l
        and.b   #0xF0, r4l
        mov.b   r4l, @TCSR_3:32
1:      bset    #7, @fw_amp_req:32              ; amplifier request released
        bclr    #2, @fw_amp_req:32
        bra     l_done:16
lv_f2a: mov.b   r4h, r4h
        beq     1f:16
        jsr     @fw_dtmf_stop:24
1:      bset    #7, @fw_amp_req:32
        bclr    #3, @fw_amp_req:32
        bra     l_done:16
