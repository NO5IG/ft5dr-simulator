/* Public API of libh8sx (appended to the generated core so it can use its statics). */
int h8_halt_reason, h8_halt_sig;
unsigned h8_halt_pc;
unsigned char h8_io_hook[65536];
unsigned char *h8_mem;
h8_io_read_fn h8_io_read;
h8_io_write_fn h8_io_write;

static struct sim_state_s the_sd;
static struct h8300_sim_cpu the_cpu;
static struct h8300_sim_state the_state;
static int stop_request;

unsigned char *h8_init (h8_io_read_fn rd, h8_io_write_fn wr)
{
  memset (&the_sd, 0, sizeof the_sd);
  memset (&the_cpu, 0, sizeof the_cpu);
  the_sd.cpu.arch = &the_cpu;
  the_sd.arch = &the_state;
  h8300hmode = h8300smode = h8300sxmode = 1;
  h8300_normal_mode = 0;
  init_pointers_needed = 1;
  init_pointers (&the_sd);
  h8_mem = h8_get_memory_buf (&the_sd.cpu);
  h8_io_read = rd;
  h8_io_write = wr;
  return h8_mem;
}

void h8_set_io_hook (unsigned addr, int on) { h8_io_hook[addr & 0xffff] = on; }
unsigned h8_get_reg_ (int n) { return n == PC_REGNUM ? the_cpu.pc : the_cpu.regs[n]; }
void h8_set_reg_ (int n, unsigned v) { if (n == PC_REGNUM) the_cpu.pc = v; else the_cpu.regs[n] = v; }
void h8_stop (void) { stop_request = 1; }
int h8_halt_info (unsigned *pc) { *pc = h8_halt_pc; return (h8_halt_reason << 8) | h8_halt_sig; }

/* Run up to n instructions.  Returns the number executed; stops early on halt
   (illegal insn, sleep, ...) or h8_stop().  */
long h8_run (long n)
{
  long i;
  stop_request = 0;
  h8_halt_reason = 0;
  for (i = 0; i < n && !h8_halt_reason && !stop_request; i++)
    step_once (&the_sd, &the_sd.cpu);
  return i;
}

/* h8_step: h8_run (n), then say whether the caller's device models could have
   anything to do: bit 0 = the core halted, bit 1 = one of the watched register
   bytes (the ones the device models read every tick, which the firmware
   writes without a callback) no longer holds the value it had at the last
   h8_watch_sync.  n = 0 only compares the watched bytes.  */
#define H8_NWATCH 32
static unsigned h8_watch_addr[H8_NWATCH];
static unsigned char h8_watch_val[H8_NWATCH];
static int h8_nwatch;

int h8_watch (unsigned addr)
{
  if (h8_nwatch == H8_NWATCH) return 0;
  h8_watch_addr[h8_nwatch++] = addr & 0xffffff;
  return 1;
}
void h8_watch_sync (void)
{
  for (int k = 0; k < h8_nwatch; k++) h8_watch_val[k] = h8_mem[h8_watch_addr[k]];
}
int h8_step (long n)
{
  int flags = 0;
  if (n > 0)
    {
      h8_run (n);
      if (h8_halt_reason) flags |= 1;
    }
  for (int k = 0; k < h8_nwatch; k++)
    if (h8_mem[h8_watch_addr[k]] != h8_watch_val[k]) { flags |= 2; break; }
  return flags;
}

/* Take an interrupt/exception through vector number `vec` (interrupt mode 2:
   EXR and CCR/PC are stacked, I-level set to `prio`).  Returns 0 if masked.  */
int h8_interrupt (int vec, int prio, int nmi)
{
  unsigned exr = the_cpu.regs[EXR_REGNUM], ccr = the_cpu.regs[CCR_REGNUM];
  unsigned sp = the_cpu.regs[SP_REGNUM];
  int mode2 = prio >= 0;
  if (!nmi)
    {
      if (mode2 ? (prio <= (int) (exr & 7)) : (ccr & 0x80))
        return 0;
    }
  sp -= 4;
  mem_w (sp, 4, ((ccr & 0xff) << 24) | (the_cpu.pc & 0xffffff));
  if (mode2)
    {
      sp -= 2;
      mem_w (sp, 2, (exr & 0xff) << 8);
      the_cpu.regs[EXR_REGNUM] = (exr & ~0x87) | (nmi ? 7 : prio);
    }
  else
    the_cpu.regs[CCR_REGNUM] = ccr | 0x80;
  the_cpu.regs[SP_REGNUM] = sp;
  the_cpu.pc = mem_r (the_cpu.regs[VBR_REGNUM] + vec * 4, 4) & 0xffffff;
  return 1;
}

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

/* Port H carries two bit-banged I2C buses:
     PH0 = SDA, PH1 = SCL   one 1 Mbit 24-series EEPROM (M24M01 class: device
                            address 0xA0 for the lower 64 KiB and 0xA2 for the
                            upper, two address bytes, 256-byte write pages)
     PH6 = SDA, PH7 = SCL   one register-addressed device at 0x30 (a write is
                            register number, then values; see the README)
   The firmware lets SDA go high by switching the pin to input (PHDDR), so both
   PHDR and PHDDR are watched.  Changes of the PHDR bits in h8_ph_pass are also
   handed to the ordinary write callback (h8_ph_old holds the previous value),
   and h8_ph_ext gives the levels on the pins that are inputs.  */
#define PORTH 0xfffba0
#define PHDR  0xfffba4
#define PHDDR 0xfffba8
#define I2CMEM_SIZE 0x20000
unsigned char h8_i2cmem[I2CMEM_SIZE];
unsigned long h8_i2cmem_writes;
unsigned char h8_ph_ext = 0xff, h8_ph_pass, h8_ph_old;
int h8_i2c_trace;

struct i2c_bus
{
  int scl, sda;                 /* bus levels as the master last drove them */
  int out;                      /* level the slave puts on SDA (1 = released) */
  int active, tx, turn, bit, acked, n;
  unsigned shift, data;
  int (*rx) (unsigned b, int n);        /* byte n of a write (0 = device address); returns 0 to NAK,
                                           1 to ACK, 2 to ACK and turn round (a read follows) */
  unsigned (*next) (void);              /* next byte to send to the master */
  void (*stop) (void);
};

static void i2c_step (struct i2c_bus *i, int scl, int sda)
{
  if (scl && i->scl && sda != i->sda)
    {
      if (!sda)                                     /* START */
        { i->active = 1; i->tx = i->turn = 0; i->bit = 0; i->n = 0; }
      else                                          /* STOP */
        {
          if (i->active && i->stop) i->stop ();
          i->active = 0;
        }
      i->out = 1;
    }
  else if (i->active && scl != i->scl)
    {
      if (scl)                                      /* rising: a bit is sampled */
        {
          if (!i->tx) { if (i->bit < 8) i->shift = ((i->shift << 1) | sda) & 0xff; }
          else if (i->bit == 8) i->acked = !sda;
          i->bit++;
        }
      else if (!i->tx)                              /* falling, receiving */
        {
          if (i->bit == 8)
            {
              int r = i->rx (i->shift, i->n++);
              if (!r) { i->active = 0; i->out = 1; }
              else { i->out = 0; i->turn = r == 2; }           /* acknowledge */
            }
          else if (i->bit == 9)
            {
              i->out = 1; i->bit = 0;
              if (i->turn) { i->tx = 1; i->data = i->next (); i->out = (i->data >> 7) & 1; }
            }
        }
      else                                          /* falling, sending */
        {
          if (i->bit < 8) i->out = (i->data >> (7 - i->bit)) & 1;
          else if (i->bit == 8) i->out = 1;
          else
            {
              i->bit = 0;
              if (i->acked) { i->data = i->next (); i->out = (i->data >> 7) & 1; }
              else { i->out = 1; i->active = 0; }
            }
        }
    }
  i->scl = scl; i->sda = sda;
}

/* -- the EEPROM -- */
static struct { unsigned addr, addr0; int nwr, dirty; } ee;
unsigned char *h8_i2cmem_buf (void) { return h8_i2cmem; }
int h8_i2cmem_take_dirty (void) { int d = ee.dirty; ee.dirty = 0; return d; }

static int ee_rx (unsigned b, int n)
{
  if (n == 0)
    {
      if ((b & 0xfc) != 0xa0) return 0;
      ee.addr = (ee.addr & 0xffff) | ((b & 2) << 15);
      ee.nwr = 0;
      return (b & 1) ? 2 : 1;
    }
  if (n == 1) ee.addr = (ee.addr & 0x100ff) | (b << 8);
  else if (n == 2) { ee.addr = (ee.addr & 0x1ff00) | b; ee.addr0 = ee.addr; }
  else
    {
      h8_i2cmem[ee.addr] = b;
      ee.addr = (ee.addr & 0x1ff00) | ((ee.addr + 1) & 0xff);      /* stays inside the page */
      ee.dirty = 1; ee.nwr++;
      h8_i2cmem_writes++;
    }
  return 1;
}
static unsigned ee_next (void)
{
  unsigned v = h8_i2cmem[ee.addr];
  ee.addr = (ee.addr + 1) & (I2CMEM_SIZE - 1);
  return v;
}
static void ee_stop (void)
{
  if (h8_i2c_trace)
    fprintf (stderr, "[i2c] eeprom %s addr=%05x n=%d pc=%06x\n", ee.nwr ? "write" : "read/seek",
             ee.addr0, ee.nwr, the_cpu.pc);
}

/* -- the device at 0x30: 256 registers; every register write is also logged
      (register << 8 | value) for whoever models the chip -- */
#define I2CDEV_ADDR 0x30
#define I2CDEV_LOG 4096
unsigned char h8_i2cdev_reg[256];
unsigned short h8_i2cdev_log[I2CDEV_LOG];
unsigned long h8_i2cdev_writes;
int h8_i2cdev_present = 1;
static unsigned i2cdev_ptr;
unsigned char *h8_i2cdev_buf (void) { return h8_i2cdev_reg; }

static int dev_rx (unsigned b, int n)
{
  if (n == 0)
    return (h8_i2cdev_present && (b & 0xfe) == I2CDEV_ADDR) ? ((b & 1) ? 2 : 1) : 0;
  if (n == 1) { i2cdev_ptr = b; return 1; }
  h8_i2cdev_reg[i2cdev_ptr & 0xff] = b;
  h8_i2cdev_log[h8_i2cdev_writes++ % I2CDEV_LOG] = ((i2cdev_ptr & 0xff) << 8) | b;
  if (h8_i2c_trace)
    fprintf (stderr, "[i2c] dev30 reg %02x <- %02x pc=%06x\n", i2cdev_ptr & 0xff, b, the_cpu.pc);
  i2cdev_ptr++;
  return 1;
}
static unsigned dev_next (void) { return h8_i2cdev_reg[i2cdev_ptr++ & 0xff]; }

static struct i2c_bus i2c_ee = { 1, 1, 1, .rx = ee_rx, .next = ee_next, .stop = ee_stop };
static struct i2c_bus i2c_dev = { 1, 1, 1, .rx = dev_rx, .next = dev_next };

void h8_ph_set_ext (unsigned v) { h8_ph_ext = v; }

/* Power-on reset of the built-in devices: both I2C buses idle, the device at
   0x30 back to all-zero registers.  The EEPROM keeps its contents.  */
void h8_dev_reset (void)
{
  struct i2c_bus *b[2] = { &i2c_ee, &i2c_dev };
  for (int k = 0; k < 2; k++)
    {
      b[k]->scl = b[k]->sda = b[k]->out = 1;
      b[k]->active = b[k]->tx = b[k]->turn = b[k]->bit = b[k]->acked = b[k]->n = 0;
      b[k]->shift = b[k]->data = 0;
    }
  ee.addr = ee.addr0 = 0; ee.nwr = 0;
  memset (h8_i2cdev_reg, 0, sizeof h8_i2cdev_reg);
  i2cdev_ptr = 0;
  h8_ph_old = 0;
  stop_request = 0;
  h8_halt_reason = 0;
}
void h8_ph_set_pass (unsigned v) { h8_ph_pass = v; }

void h8_dev_write (unsigned addr, unsigned v)
{
  unsigned old = h8_mem[addr];
  h8_mem[addr] = v;
  if (addr == PHDR || addr == PHDDR)
    {
      unsigned line = h8_mem[PHDR] | ~h8_mem[PHDDR];      /* an input pin is pulled high */
      i2c_step (&i2c_ee, (line >> 1) & 1, line & 1);
      i2c_step (&i2c_dev, (line >> 7) & 1, (line >> 6) & 1);
      if (addr == PHDR && ((old ^ v) & h8_ph_pass))
        {
          h8_ph_old = old;
          h8_io_write (addr, 1, v);
        }
    }
}

unsigned h8_dev_read (unsigned addr)
{
  if (addr == ADCSR)
    return adc_poll ();
  if (addr == PORTH)
    {
      unsigned ddr = h8_mem[PHDDR];
      unsigned ext = h8_ph_ext;
      if (!(i2c_ee.out & i2c_ee.sda)) ext &= ~0x01;
      if (!(i2c_dev.out & i2c_dev.sda)) ext &= ~0x40;
      return (h8_mem[PHDR] & ddr) | (ext & ~ddr & 0xff);
    }
  return h8_mem[addr];
}

/* Forget cached decodes (call after changing code bytes below DCACHE_SIZE). */
void h8_flush_cache (void) { if (dcache_valid) memset (dcache_valid, 0, DCACHE_SIZE / 2); }

/* Forget every decoded instruction.  Call after code below DCACHE_SIZE was rewritten (a
   firmware image loaded over one that has already run): the core decodes each address once.  */
void h8_flush_code (void)
{
  if (dcache_valid)
    memset (dcache_valid, 0, DCACHE_SIZE / 2);
}
