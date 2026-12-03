/* Addresses in Yaesu's FT5D MAIN V1.21 that patch code refers to.  docs/cw-mod/hooks.md and
   docs/cw-mod/tx-side.md have the evidence for each.  Code: where the original instruction
   stream continues or a routine lives.  RAM / registers: 24-bit addresses, use them with @sym:32. */

/* --- code --- */
fw_dial_isr      = 0x002AAE;   /* IRQ10 handler (vector 74): one DIAL encoder edge, posts 0x80 / 0x81 to FFBC17 */
fw_tick_isr      = 0x002A7E;   /* TPU5 compare match A handler (vector 110): the firmware's 5 ms tick */
fw_dac_flush     = 0x0035D8;   /* sends every DAC channel whose shadow byte changed; clobbers er1, r2, r6l */
fw_ptt_scan      = 0x01068E;   /* PTT scanner: reads PORTF bit 7 into r2l */
fw_key_ab_vfo    = 0x021506;   /* handler of the A/B key on the VFO screen */
fw_key_back_vfo  = 0x023568;   /* handler of the BACK key on the VFO screen */
fw_key_reject    = 0x0426E0;   /* "key not accepted": reject beep, event consumed */
fw_key_ignore    = 0x0426E4;   /* "key does nothing": no beep, event consumed */
fw_send_frame    = 0x00BBAC;   /* checksums and sends the frame built at FF3D74 to SUB */
fw_pll_word      = 0x03A6A0;   /* one LMX2571 word: r1l = CS bit (7 = PLL A), r2l = register, r3 = data;
                                  clobbers er3, r6l; needs PEDDR = FF, PE2 / PE3 low */
fw_tone_stop     = 0x03766C;   /* stops TPU1 when neither tone generator is enabled */
fw_tone_start    = 0x037686;   /* starts TPU1 (tone sample interrupt, 6552 Hz); clobbers r4 */
fw_dtmf_stop     = 0x03B470;   /* two-tone generator off, DADR0 = 7F; clobbers r4l */
fw_dcs_stop      = 0x03155C;   /* stops TPU0 (DCS encoder) */

/* --- firmware RAM --- */
fw_tick_cnt      = 0xFF94B8;   /* three bytes the tick handler counts down to 0 */
fw_key_event     = 0xFFA9F3;   /* key event for the dispatcher, 0xFF = none */
fw_key_flags     = 0xFFA9F4;   /* bit 7: the event is a long press */
fw_ptt_state     = 0xFFA9F0;   /* 0 wait for release, 1 idle, 2 pressed, 3 PTT-delay running */
fw_beep_req      = 0xFFAAE8;   /* write a beep number here; 0 = none, 0xFF = stop */
fw_beep_state    = 0xFFAAF0;   /* beep sequencer state, 0 = idle */
fw_disp_dirty    = 0xFF817E;   /* bit 1: rebuild the screen frame */
fw_frame_len     = 0xFF3D72;   /* word: length of the frame in fw_frame */
fw_frame         = 0xFF3D74;   /* frame to SUB: type, screen, LEN, header sum, payload from +6 */
fw_frame_mode_a  = 0xFF3DD3;   /* F1 00 frame, payload 89: band A mode icon */
fw_frame_mode_b  = 0xFF3E1F;   /* F1 00 frame, payload 165: band B mode icon */
fw_enc_edge      = 0xFF8170;   /* bit 1: which IRQ10 edge the DIAL handler waits for */
fw_tx            = 0xFF94C0;   /* 0 receive, 1 transmit, 2 transmission refused */
fw_tx_state      = 0xFFAADD;   /* transmit state machine: 2 = on the air, 3 = unlocked */
fw_tx_auto       = 0xFFAADB;   /* requests for firmware-initiated transmissions (APRS beacon) */
fw_tone_flags    = 0xFFAADA;   /* bit 7 CTCSS generator, bit 2 two-tone (DTMF) generator */
fw_tone_ph1      = 0xFFAAC2;   /* two-tone generator: phases and increments (words) */
fw_tone_ph2      = 0xFFAAC4;
fw_tone_inc1     = 0xFFAAC6;
fw_tone_inc2     = 0xFFAAC8;
fw_dac_tone0     = 0xFFA99E;   /* DAC shadows: dacA ch 0 and ch 4, sub-tone level */
fw_dac_tone4     = 0xFFA9A2;
fw_dac_mic       = 0xFFA9A3;   /* dacA ch 5, microphone gain (0 = muted) */
fw_dac_power     = 0xFFA9B0;   /* dacB ch 2, transmit power reference (0 = no carrier) */
fw_amp_req       = 0xFFA9E9;   /* speaker amplifier requests: bit 2 beep, bit 3 DTMF, bit 7 changed */
fw_r8_base       = 0xFF9514;   /* word: LMX2571 R8 without FSK_EN */
fw_opband        = 0xFF8EA0;   /* bit 6: band B is the operating band */
fw_mode_a        = 0xFF8D20;   /* band A mode: 0 analogue, 1 digital, 2 AMS */
fw_mode_b        = 0xFF8DD5;
fw_ams_a         = 0xFF8EB6;   /* AMS: mode chosen for band A, below 4 = digital */
fw_ams_b         = 0xFF8EC5;

/* --- on-chip registers --- */
PORT6   = 0xFFFF45;            /* bit 1 = RxD4 pin (DATA jack serial input) */
PORTF   = 0xFFFF4E;            /* bit 7 PTT (high = pressed), bit 4 MONI, bit 5 SQL (low = pressed) */
PORTD   = 0xFFFF4C;            /* bits 0-6: BACK PMG V/M GM/X BAND A/B F-MENU, low = pressed */
PEDR    = 0xFFFF5D;            /* port E data: synthesizer bus */
PEDDR   = 0xFFFB8D;
DADR1   = 0xFFFF69;            /* on-chip D/A channel 1 (sub-tone) */
ISR     = 0xFFFF36;            /* word: IRQ status, bit 10 = IRQ10F */
ISCRH   = 0xFFFD68;            /* word: IRQ sense control, bits 5:4 = IRQ10 edge */
SCR4    = 0xFFFE92;            /* SCI4 (DATA jack): bit 6 RIE, bit 4 RE */
TSR5    = 0xFFFEF5;            /* TPU5 status: bit 0 TGFA */
TCSR_3  = 0xFFFEC3;            /* TMR3: bits 1:0 = 3 -> TMO3 toggles at compare match A (beep) */
TCORA_2 = 0xFFFEC4;            /* word TCORA_2:TCORA_3, beep half-period in 4 us counts, minus 1 */
TCNT_2  = 0xFFFEC8;            /* word TCNT_2:TCNT_3 */

/* --- RAM the firmware never touches, cleared to 0 at reset and at wake-up (FF6500-FF72FF) --- */
cw_ram = 0xFF7000;
