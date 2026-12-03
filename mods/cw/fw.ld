/* Addresses in Yaesu's FT5D MAIN V1.21 that patch code refers to.  docs/cw-mod/hooks.md has the
   evidence for each.  Code: where the original instruction stream continues or a routine lives.
   RAM / registers: 24-bit addresses, use them with @sym:32. */

/* --- code --- */
fw_tick_isr      = 0x002A7E;   /* TPU5 compare match A handler (vector 110): the 5 ms tick */
fw_soft_tick     = 0x0036BE;   /* called every main-loop pass; runs the 10 ms down-counters */
fw_ptt_scan      = 0x01068E;   /* PTT scanner: reads PORTF bit 7 into r2l */
fw_ptt_scan_cont = 0x010692;   /* ... continues here with r2l = 0x80 (pressed) or 0 */
fw_key_back_vfo  = 0x023568;   /* handler of the BACK key on the VFO screen */
fw_key_reject    = 0x0426E0;   /* "key not accepted": reject beep, event consumed */
fw_key_ignore    = 0x0426E4;   /* "key does nothing": no beep, event consumed */
fw_send_frame    = 0x00BBAC;   /* checksums and sends the frame built at FF3D74 to SUB */

/* --- firmware RAM --- */
fw_tick_cnt      = 0xFF94B8;   /* three bytes the tick handler counts down to 0 */
fw_key_event     = 0xFFA9F3;   /* key event for the dispatcher, 0xFF = none */
fw_key_flags     = 0xFFA9F4;   /* bit 7: the event is a long press */
fw_ptt_state     = 0xFFA9F0;   /* 0 wait for release, 1 idle, 2 pressed, 3 PTT-delay running */
fw_beep_req      = 0xFFAAE8;   /* write a beep number here; 0 = none, 0xFF = stop */
fw_disp_dirty    = 0xFF817E;   /* bit 1: rebuild the screen frame */
fw_frame_len     = 0xFF3D72;   /* word: length of the frame in fw_frame */
fw_frame         = 0xFF3D74;   /* frame to SUB: type, screen, LEN, header sum, payload from +6 */

/* --- on-chip registers --- */
PORT6 = 0xFFFF45;              /* bit 1 = RxD4 pin (DATA jack serial input) */
PORTF = 0xFFFF4E;              /* bit 7 PTT (high = pressed), bit 4 MONI, bit 5 SQL (low = pressed) */
PORTD = 0xFFFF4C;              /* bits 0-6: BACK PMG V/M GM/X BAND A/B F-MENU, low = pressed */

/* --- RAM the firmware never touches, cleared to 0 at reset and at wake-up (FF6500-FF72FF) --- */
cw_ram = 0xFF7000;
