# Knock-control trace from 0xFFFF04BB (2026-12-11)

ROM: LF6A400J. The car's ROM, LF6A401A (24 Oct read), is byte-identical for every table below.

## RAM block

- The knock state block is 0xFFFF0480 to 0xFFFF04C8. Its base pointer is 0xFFFF03E0, and offsets are given from that base.
- 0x9FA74 only zeroes the block: it is the reset/init routine, called from 0x7D9BC. It does not compute anything.
- The block's main logic is in 0xA031C (called from 0x4B2D6). 0x9BDF4 (from 0x49E70) and 0x9CBF8 (from 0x4B2D6) fill 0xFFFF0480 to 0xFFFF04A1.

## Zone selector 0xA3118 (called at 0xA03D0)

- Inputs:
  - X = RAM2 0xFFFF2ADA. This is engine speed. The breakpoints scale as raw / 256 * 50 rpm.
  - Y = RAM2 0xFFFF09B4. This is a pressure or load value. In logs it tracks MAP roughly 10 kPa behind; the scale is raw / 256.
- X breakpoints: u16[6] at 0x14AFC = 2100, 3000, 3400, 3800, 4300, 8000 rpm. Hysteresis is u16 0x14B08 = 256 raw (50 rpm).
- Y breakpoints: u16[4] at 0x14AF2 = 110, 130, 150, 170 (raw / 256). Hysteresis is u16 0x14AFA = 640 raw (2.5).
- Output: zone index = col*5 + row, giving 35 zones (0 to 34). It is stored to 0xFFFF04BC.
- knocklog.py's "Knock Sum" column reads this address, so that column is the zone index, not a knock count.
- Per-zone byte: a 1D lookup via descriptor 0x2DAD8 (n=35, axis 0x14B2D, data 0x14B0A). The result is stored to 0xFFFF04BD.
- Flag map at 0x14B0A, 35 bytes. A 1 marks a low-rpm, high-load triangle:

| Y \ rpm | <2100 | 2100-3000 | 3000-3400 | 3400-3800 | 3800-4300 | 4300-8000 | >8000 |
|---|---|---|---|---|---|---|---|
| <110 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 110-130 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| 130-150 | 0 | 1 | 1 | 0 | 0 | 0 | 0 |
| 150-170 | 0 | 1 | 1 | 1 | 0 | 0 | 0 |
| >170 | 0 | 1 | 1 | 1 | 1 | 0 | 0 |

## Flag consumer 0xA5128 (called at 0xA0F18)

- Signature: (state = 0xFFFF04A2, clear = 0xFFFF04B5 bit, zoneflag = 0xFFFF04BD, out).
- out = 1 if state is in {1, 4..11} or zoneflag == 1. Otherwise out holds its previous value. The clear input forces it to 0.
- The latch drives 0xFFFF04B5 bit 0x80. 0xFFFF04B5 is also read by 0xA006C (via 0xA36D0, 0xA3704, 0xA5124 and 0xA5174).
- A 35-entry u16 per-zone array is copied right after this in 0xA031C. It may be per-zone learned values.

## Log cross-check (knocklog_20261210_23*.csv)

- Zone 0: below 2,149 rpm.
- Zone 5: 2,101 to 2,801 rpm.
- Zone 6: 2,257 to 2,618 rpm at MAP 127 to 140 kPa.
- Zone 7: MAP 140 to 152 kPa.
- The 23:52 knock event happened in zones 5 and 6. Zone 6 is flagged.

## Not yet found

- The knock-sensor signal path: noise floor, threshold and window tables. This is likely the 0x9BDF4 subtree. Scalars it reads include 0x19C08, 0x19C09, 0x19C0A, 0x19BF0 to 0x19BF4, 0x1E10E, 0x1E10F, 0x1E263 to 0x1E268, 0x122AC, 0x1AFE0, 0x1AFE2 and 0x19DBE.
- What 0xFFFF04B5 bit 0x80 changes downstream.

## Update: the real 0xFFFF04BB writer

- The writer is 0xA304C, called from 0xA031C at about 0xA0F9x via PTR 0xA12C0. Its inputs are:
  - param_1 = RAM2 0xFFFF0C1A, the knock retard quantity before filtering
  - param_2 = 0xFFFF06DA bit 1
  - param_3 = 0xFFFF2A03 bit 7
  - param_4 = 0xFFFF04BA, which sets the clamp limit
  - param_5 = 0xFFFF3669
  - param_6 = 0xFFFEF32B bit 3, which forces 0
- What it does:
  - Clamps 0x0C1A against the limit 04BA*(16 - param_5)*16.
  - Rate-filters the result through helper PTR 0xA3114, with the rate byte from ROM 0xD058. ROM 0xD058 is 255 in LF6A400J.
  - Outputs the high byte to 04BB. The filter state is at 0xFFFF19B8 and 0xFFFEC2B4.
- Log check: the FBK column takes the values 0, -0.352, -0.703, -1.055, -1.406 and -2.812 deg. These are 1-count steps, which fits a filtered feedback correction. So 04BB as "feedback knock" holds up.
- The knock/no-knock decision and the step size are upstream, in whatever writes 0xFFFF0C1A. That writer is not traced yet.
- Zone index vs FLKC: zones 0 and 5 each show several FLKC values within one drive, so the test can't tell whether the zone index is the FLKC cell.
- The Y axis (0xFFFF09B4) is inferred only. Its writer is 0x7E3C0, which has not been decompiled.
- knocklog.py now names the 0xFFFF04BC column "Knock Zone". knockwatch.py accepts both the old and the new header.

## Full feedback-knock chain (traced 2026-12-11)

All tables below are byte-identical in LF6A400J and LF6A401A (24 Oct read).

### 1. Detection (0xA12DC)

- Per cylinder: knock = intensity 0xFFFF1620[cyl] > threshold 0xFFFF162C[cyl]. The cylinder is 0xFFFF2A02 (1 to 4).
  - The comparison is in 0xA4000. A second condition (0xFFFF2A06[cyl] >= ROM u16 0xCC4E = 65535) is effectively off.
  - The result sets 0xFFFF2A03 bit 7, the knock-detected flag.
- Thresholds come from 0xA33A4. It reads four per-cylinder u16 tables of 16 entries each, indexed by byte 0xFFFF2A04:
  - cyl1 0xCBCE, cyl2 0xCBEE, cyl3 0xCC0E, cyl4 0xCC2E
  - Scale raw/256, range 8.0 to 12.1.
  - Lowest (most sensitive) entries: cyl2 index 4 = 8.0 and index 9 = 9.5; cyl1 index 0 to 1 = 9.0.
- The index 0xFFFF2A04 is computed in 0x3BF24 from (0xFFFF2988 >> 1) - 40. It is probably an engine-speed band, but the band edges are not confirmed.
- Intensity 0xFFFF1620 comes from 0xA2430 (641 lines, not decoded yet).
- Secondary detector: 0xA3AC8 compares 0xFFFF1620 against 0xFFFF1634 (from 0xA33F0, tables 0xD05A, 0xD07A, 0xD09A, 0xD0BA) and sets 0xFFFF04B3 bit 6. All of those tables are 0xFFFF, so this detector is disabled.

### 2. State machine (0x9EA38) -> 0xFFFF04A2

- Knock flag set, retard allowed (zone value between the lower limit and 0, range >= 6) -> states 8 to 11 (retard).
- No knock -> states 5 to 7 (recover). These need the counter 0xFFFF0C36 >= ROM u16 0xCDAA = 100 knock-free events.
- **Zone flag 0xFFFF04BD == 1 blocks states 4 to 7.** In the flagged low-rpm, high-load zones there is no recovery, so retard taken there is kept.
- Reset input 0xFFFF04B4 bit 0 -> state 2. 0xFFFF04B1 in {1,2,3} clears all zones (in 0x9E6CE).

### 3. Per-zone update (0x9E6CE)

- Works on the RAM array 0xFFFF389C: s16 x 35 zones, one per zone index from 0xA3118.
- Step sizes are in ROM 0xCDA0 (s16 each):
  - [0] = 1024: states 9 to 11 retard, -1.406 deg
  - [1] = 1024: state 8 retard, -1.406 deg
  - [2] = 256: recover, +0.352 deg
- The logs match these exactly: FBK steps of -1.406 deg, recovery steps of 0.352 deg.
- Limits:
  - Upper (advance) = range * (16 - split) * 16
  - Lower (retard) = -range * split * 16
  - split = ROM byte 0xCDF6 = 11 (stored to 0xFFFF3669 by 0x9FA10)
  - 1 deg = 728 raw (256 raw = 0.3516 deg)
  - So the retard limit is about range * 0.242 deg, and the advance limit is about range * 0.110 deg.

### 4. Range 0xFFFF04BA (0xA2F20)

- range = DAM * A + (1 - DAM) * B, capped at 255.
- The blend factor is 0xFFFF0E90. It is very likely DAM/IAM, because 0x89E04 uses it the same way in base timing.
- Table A: descriptor 0x2DA94, data u8 16x16 at 0xCF58.
- Table B: descriptor 0x2DA80, data 0xCE58.
- Rows are engine speed 0xFFFF2994. The axis at 0xCE38 (A) / 0xCDF8 (B) is raw/256*50 = 400 to 6000 rpm.
- Columns are 0xFFFF09B4. The axis at 0xCE18 is raw/256 = 10 to 220, inferred to be a pressure.
- Columns below about 40 to 50 are 0, so feedback is off at light load.

### 5. Output (0xA304C)

- 0xFFFF0C1A = 0xFFFF389C[zone], taken in 0x9EEA8.
- It is clamped, then rate-filtered (ROM 0xD058 = 255), and its high byte goes to 0xFFFF04BB. This is the logged FBK.

### Log consequence

- At 156 s FBK went from -2.81 to -1.41 and then 0 as the zone changed 6 -> 5 -> 0. Each zone holds its own stored value.
- That was not recovery: zone 6 is flagged, so it can't recover there.

### Still open

- The intensity calculation (0xA2430), which covers the knock window, gain and background.
- The exact band edges for 0xFFFF2A04.
- How FLKC/DAM learning (not this feedback path) consumes knock events.

## Corrections after review (2026-12-11)

These override the earlier sections where they conflict.

### Feedback array index

- The feedback array 0xFFFF389C is indexed by 0xFFFF04A3. That index is a second zone selector, 0x9EC30, called at 0xA034C. It uses the same inputs (0xFFFF2ADA rpm, 0xFFFF09B4) with its own table at 0xCDAC:
  - rpm 2400 / 4400 / 7200 / 10000 / 11000 / 12000, hysteresis 50
  - Y 40 / 80 / 140 / 255 (raw/256), hysteresis 1.55
- The 0x14AF2 grid (0xFFFF04BC, A3118) only provides the no-recovery flag. It is not the storage cell.

### Hard clamp

- 0x9E68C clamps the committed value to between -14 and +3 counts of the high byte. These are ROM s8 at 0xCDA6 and 0xCDA7, giving -4.92 deg and +1.05 deg.
- The 0x04BA range only gates the recovery ceiling and the state choice. Strike "retard limit = range*0.242 deg".

### Log, 152.9 to 160.4 s

- FBK went 0 -> -2.812 in a single sample. That is two 1.406-deg detections, or a stored value, within about 0.1 s. It held at -2.812 through the load and went to 0 when off throttle (gated).
- Back on throttle at 156.0 it read -1.406, then recovered +0.352 deg about every 1.0 s (157.4, 158.4, 159.4, 160.4).
- So recovery is real, at about 0.35 deg per second. That puts the 100-count delay at roughly a 10 ms task, which is inferred.
- The earlier "not recovery" paragraph and the night report's "two -1.41 steps over 2.3 s" are wrong.
- The "knock %" table counts samples with correction held, not knock events.

### Inferred, not proven

- 0x0E90 = DAM (its only static writer stores 0)
- 0x2994 = rpm (from the scale fit)
- 0x09B4 = pressure
- The /256 threshold scale
- The meaning of the 0x2A04 index

## Knock intensity, 0xA2430 (decoded 2026-12-11)

Signature: (cyl 1 to 4, band index, ...). It is called from 0xA12DC with cyl = 0xFFFF2A02 and band = 0xFFFF2B2B / 0xFFFF2A04 (inferred).

### Per-cylinder gain

- Read with helper 0x16BA04: byte[16] indexed by band.
- cyl1 0x14AAF: 32 x6, 48, then 64 x9 (64 from band 7 up)
- cyl2 0x14ABF: 32 x6, 40, 48, 40, then 32 x7
- cyl3 0x14ACF: all 32
- cyl4 0x14ADF: all 32
- Cap is ROM byte 0x14AEF = 64. Neutral is 32. All identical in 401A.

### Ratio

- The raw block is 32 x u16 (4 groups of 8). For each sample k, the routine forms gain * raw[k].
- Each stored value = (u16 X << 13) / (gain * raw[k]), capped at 0xFFFF. The divide is helper 0x16C588, an SH div1 unsigned 32/16. The results go to state 0xFFFEC278 + 0x1C onwards.
- With gain 32 this is 256 * X / raw[k]: a signal/background ratio in /256 units. That explains why the thresholds (0xCBCE etc.) are 8.0 to 12.1.
- A higher gain lowers intensity, so the cylinder is less sensitive:
  - cyl1 needs 2x the ratio from band 7 up
  - cyl2 needs 1.25 to 1.5x in bands 6 to 8
  These are factory noise compensations.
- Which of X and raw[k] is the peak and which is the background (reference) is inferred.
- The selection logic after the divide picks a channel by a bitmask (stack masks at 0xA2B20 and 0xA2C0E). That part is not fully decoded.

### Parameter block (ROM 0xCBC0)

- Contents: [193, 193, 193, 193, 0, 5, 30, 10, 20, 2, 140, 2, 3, 0, 9, 0]
- [12] = 3 caps a counter at 5 or below.
- [0..3] = 193 are per-cylinder values. Window or reference init is suspected, not proven.

### Effective per-cylinder sensitivity

Effective sensitivity = threshold * gain / 32. Higher means less sensitive.

- cyl2 at band 4: 8.0 * 32/32 = 8.0. This is the most sensitive point in the whole map.
- cyl1 at bands 7+: 12 * 2 = 24.

### Not decoded

- The source of raw[k] and X: the knock DSP/ADC sampling, window timing and filter.
- The exact rpm edges of the band index.
