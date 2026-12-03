/* ---- built-in fast devices (I/O hook value 2, byte accesses) --------------
   These are the on-chip registers the FT5DR firmware bangs on far too often
   for a Python callback.  */

/* A/D converter.  Setting ADST starts a conversion that is finished by the
   time ADCSR is next read: single mode converts channel CH and clears ADST,
   scan mode (ADCR.SCANE) refreshes the whole group and leaves ADST set.
   Inputs come from h8_analog[ANn], 10-bit left aligned.  */
#define ADDRA 0xffff90
#define ADCSR 0xffffa0
#define ADCR  0xffffa1
unsigned short h8_analog[8];
unsigned long h8_adc_count[8];
unsigned short *h8_analog_buf (void) { return h8_analog; }

static void adc_convert (unsigned ch)
{
  ch &= 7;
  h8_mem[ADDRA + 2 * ch] = h8_analog[ch] >> 8;
  h8_mem[ADDRA + 2 * ch + 1] = h8_analog[ch] & 0xc0;
  h8_adc_count[ch]++;
}

static unsigned adc_poll (void)
{
  unsigned v = h8_mem[ADCSR];
  if (v & 0x20)
    {
      unsigned ch = v & 7, cr = h8_mem[ADCR];
      if (cr & 0x20)                          /* scan: 4 (SCANS = 0) or 8 channels */
        {
          unsigned first = (cr & 0x10) ? 0 : (ch & 4);
          for (unsigned c = first; c <= ch; c++) adc_convert (c);
        }
      else
        {
          adc_convert (ch);
          v &= ~0x20;
        }
      v |= 0x80;
      h8_mem[ADCSR] = v;
    }
  return v;
}

/* Port H.  PH0 = SDA and PH1 = SCL of a bit-banged I2C bus with one 24-series
   EEPROM on it (device address 0xA0, two address bytes, 64 KiB).  The firmware
   drives SDA by switching PH0 between output and input (PHDDR), so both PHDR
   and PHDDR are watched.  Changes of the PHDR bits in h8_ph_pass are also
   handed to the ordinary write callback, and h8_ph_ext gives the levels on
   the pins that are inputs.  */
#define PORTH 0xfffba0
#define PHDR  0xfffba4
#define PHDDR 0xfffba8
unsigned char h8_i2cmem[65536];
unsigned long h8_i2cmem_writes;
unsigned char h8_ph_ext = 0xff, h8_ph_pass;
int h8_i2c_trace;
static struct
{
  int scl, sda;                 /* bus levels as the master last drove them */
  int out;                      /* level the EEPROM puts on SDA (1 = released) */
  int active, tx, bit, phase, acked, dirty, n;
  unsigned shift, addr, addr0, data;
} i2c = { 1, 1, 1 };

unsigned char *h8_i2cmem_buf (void) { return h8_i2cmem; }
int h8_i2cmem_take_dirty (void) { int d = i2c.dirty; i2c.dirty = 0; return d; }
void h8_ph_set_ext (unsigned v) { h8_ph_ext = v; }
void h8_ph_set_pass (unsigned v) { h8_ph_pass = v; }

static void i2c_byte_in (unsigned b)
{
  switch (i2c.phase)
    {
    case 0:                                         /* device address */
      if ((b & 0xfe) != 0xa0) { i2c.active = 0; break; }
      if (b & 1) { i2c.tx = 1; i2c.data = h8_i2cmem[i2c.addr]; }
      else i2c.phase = 1;
      break;
    case 1: i2c.addr = (i2c.addr & 0x00ff) | (b << 8); i2c.phase = 2; break;
    case 2: i2c.addr = (i2c.addr & 0xff00) | b; i2c.addr0 = i2c.addr; i2c.phase = 3; break;
    default:
      h8_i2cmem[i2c.addr] = b;
      i2c.addr = (i2c.addr + 1) & 0xffff;
      i2c.dirty = 1; i2c.n++;
      h8_i2cmem_writes++;
      break;
    }
}

static void i2c_update (void)
{
  unsigned dr = h8_mem[PHDR], ddr = h8_mem[PHDDR];
  int scl = (ddr & 2) ? (dr >> 1) & 1 : 1;
  int sda = (ddr & 1) ? dr & 1 : 1;
  if (scl && i2c.scl && sda != i2c.sda)
    {
      if (!sda)                                     /* START */
        { i2c.active = 1; i2c.tx = 0; i2c.bit = 0; i2c.phase = 0; i2c.n = 0; }
      else                                          /* STOP */
        {
          if (h8_i2c_trace && i2c.active)
            fprintf (stderr, "[i2c] %s addr=%04x n=%d pc=%06x\n", i2c.n ? "write" : "read/seek",
                     i2c.addr0, i2c.n, the_cpu.pc);
          i2c.active = 0;
        }
      i2c.out = 1;
    }
  else if (i2c.active && scl != i2c.scl)
    {
      if (scl)                                      /* rising: a bit is sampled */
        {
          if (!i2c.tx) { if (i2c.bit < 8) i2c.shift = ((i2c.shift << 1) | sda) & 0xff; }
          else if (i2c.bit == 8) i2c.acked = !sda;
          i2c.bit++;
        }
      else if (!i2c.tx)                             /* falling, receiving */
        {
          if (i2c.bit == 8) i2c.out = 0;            /* acknowledge */
          else if (i2c.bit == 9)
            {
              i2c.out = 1; i2c.bit = 0;
              i2c_byte_in (i2c.shift);
              if (i2c.tx) i2c.out = (i2c.data >> 7) & 1;
            }
        }
      else                                          /* falling, sending */
        {
          if (i2c.bit < 8) i2c.out = (i2c.data >> (7 - i2c.bit)) & 1;
          else if (i2c.bit == 8) i2c.out = 1;
          else
            {
              i2c.bit = 0;
              if (i2c.acked)
                {
                  i2c.addr = (i2c.addr + 1) & 0xffff;
                  i2c.data = h8_i2cmem[i2c.addr];
                  i2c.out = (i2c.data >> 7) & 1;
                }
              else { i2c.out = 1; i2c.active = 0; }
            }
        }
    }
  i2c.scl = scl; i2c.sda = sda;
}

void h8_dev_write (unsigned addr, unsigned v)
{
  unsigned old = h8_mem[addr];
  h8_mem[addr] = v;
  if (addr == PHDR || addr == PHDDR)
    {
      i2c_update ();
      if (addr == PHDR && ((old ^ v) & h8_ph_pass))
        h8_io_write (addr, 1, v);
    }
}

unsigned h8_dev_read (unsigned addr)
{
  if (addr == ADCSR)
    return adc_poll ();
  if (addr == PORTH)
    {
      unsigned ddr = h8_mem[PHDDR];
      unsigned ext = (h8_ph_ext & 0xfe) | ((h8_ph_ext & i2c.out & i2c.sda) & 1);
      return (h8_mem[PHDR] & ddr) | (ext & ~ddr & 0xff);
    }
  return h8_mem[addr];
}

