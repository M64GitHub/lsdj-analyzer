# The LSDj song format, as far as lsdj-analyzer reads it

This is the part of the LSDj save format that `lsdj_info.py` uses. Everything in the main sections
was checked against **LSDj 9.4.2** itself, in two ways:

- **Screens.** A headless emulator booted the ROM with a test save, took screenshots of the song,
  chain, phrase, instrument, table and synth screens, and they were compared with what the code
  decoded. For instruments and tables, one byte or bit was changed per run
  (`tools/lsdj_probe.py`). Fields the screen did not react to are marked "no visible effect".
- **Audio.** For timings, the emulator recorded LSDj playing a single note with a test
  instrument, and the volume or wave frame was read from the recording over time.

The allocation tables matched the actual song contents 100%. Things that are guessed or unknown
are listed under [Not decoded yet](#not-decoded-yet). The working songs of LSDj 9.3.9 and 9.4.2
saves both have format version `16` (byte `0x7FFF`); `lsdj-info` warns about any other value.

All numbers are hex, as LSDj shows them. `FF` is the usual "empty" value.

**Creating a song?** Read [Writing a save](#writing-a-save) first.

## Files

| File | Size | Contents |
| --- | --- | --- |
| `.sav` | 128 KB (`0x20000`) | Emulators such as SameBoy and BGB, and carts with 128 KB SRAM. `0x0000-0x7FFF` is the **working song** (the one you edit), followed by the file table and the compressed saved songs. |
| `.srm` | 32 KB (`0x8000`) | Only the working song. Some flash carts, e.g. Everdrive clones, save only 32 KB. |

In a 128 KB `.sav`, two more places are read:

| Offset | Size | Contents |
| --- | --- | --- |
| `0x8000` | 32 × 8 | Names of the 32 saved song slots, 8 characters, a shorter name ends at the first `00` byte |
| `0x8140` | 1 | Slot the working song was last loaded from (`00-1F`); 32 or more means none |

The rest of the second 32 KB holds LSDj's file system. Seen in real saves, meaning **not checked**
(older format docs, e.g. liblsdj, describe it this way):

| Offset | Size | Seen | Older docs say |
| --- | --- | --- | --- |
| `0x8100` | 32 | values for used slots, `A1` after them | one version/save counter per slot |
| `0x813E` | 2 | `jk` | marks the SRAM as initialized by LSDj |
| `0x8141` | 191 | slot numbers, e.g. `03 03 03…` | which slot owns each 512-byte block of compressed song data from `0x8200` (`FF` = free) |

The saved songs themselves (compressed, in those blocks) are not read yet.

The **ROM** (`.gb`) holds the drum kits. Emulators keep it next to the save with the same name
(`song.gb` + `song.sav`); when it is there, `lsdj-info` reads the kit names from it.

## The structure

```
SONG      256 rows x 4 channels (PU1 PU2 WAV NOI), each cell a chain id or FF
  └─ CHAIN     00-7F: 16 steps of (phrase id or FF, transpose)
       └─ PHRASE    00-FE: 16 steps of (note, instrument id or FF, command, value)
            └─ INSTRUMENT  00-3F: 16 setting bytes, byte 0 = type
                 ├─ TABLE       00-1F: 16 steps of (VOL, TSP, command, value, command, value)
                 └─ SYNTH       0-F (wave instruments only): 16 settings bytes + 16 wave frames
```

There are 255 phrases, not 256: `FF` means "no phrase" in a chain.

A phrase is not tied to a channel. The same phrase can be played on several channels, and one
phrase can mix instrument types (a noise instrument in a phrase that plays on PU1 is valid). How
LSDj displays the notes depends on the channel the song plays the phrase on.

## Memory map of the working song

Offsets into the first 32 KB, in address order. Tables with 255, 128 or 32 entries of 16 bytes are
stored entry after entry: step `s` of phrase `p` is at `base + p * 16 + s`.

| Offset | Size | Contents |
| --- | --- | --- |
| `0x0000` | 255 × 16 | Phrase notes, `00` = no note |
| `0x1290` | 256 × 4 | Song: row `r`, channel `c` at `0x1290 + r * 4 + c`; chain id or `FF` |
| `0x1690` | 32 × 16 | Table steps: VOL |
| `0x1E78` | 2 | Marker `rb` |
| `0x1E7A` | 64 × 5 | Instrument names, 5 characters, a shorter name ends at the first `00` byte |
| `0x2020` | 32 | One byte per table, but **not** a usable allocation (see [Tables](#tables)) |
| `0x2040` | 64 | Instrument allocation: nonzero = in use |
| `0x2080` | 128 × 16 | Chain steps: phrase id or `FF` |
| `0x2880` | 128 × 16 | Chain steps: transpose |
| `0x3080` | 64 × 16 | Instrument settings, byte 0 = type |
| `0x3480` | 32 × 16 | Table steps: TSP |
| `0x3680` | 32 × 16 | Table steps: first command id |
| `0x3880` | 32 × 16 | Table steps: first command value |
| `0x3A80` | 32 × 16 | Table steps: second command id |
| `0x3C80` | 32 × 16 | Table steps: second command value |
| `0x3E80` | 2 | Marker `rb` |
| `0x3E82` | 32 | Phrase allocation bitmap (255 bits) |
| `0x3EA2` | 16 | Chain allocation bitmap (128 bits) |
| `0x3EB2` | 16 × 16 | Synth settings |
| `0x3FB4` | 1 | Tempo in BPM (`82` = 130) |
| `0x4000` | 255 × 16 | Phrase steps: command id |
| `0x4FF0` | 255 × 16 | Phrase steps: command value |
| `0x6000` | 256 × 16 | Wave frames |
| `0x7000` | 255 × 16 | Phrase steps: instrument id or `FF` |
| `0x7FF0` | 2 | Marker `rb` |
| `0x7FFF` | 1 | Format version, `16` |

Gaps in the map are areas the analyzer does not read (grooves, settings and more).

**Markers.** The bytes `rb` at `0x1E78`, `0x3E80` and `0x7FF0` mark a valid working song. The
analyzer refuses a file without them. This also catches a save the emulator is still writing.

**Allocation bitmaps** are LSB first: item `k` is bit `k % 8` of byte `k / 8`. A chain or phrase
can be allocated but empty, and allocated but never played.

## Song

256 rows, 4 bytes per row, one per channel: PU1, PU2, WAV, NOI. A cell holds a chain id
(`00-7F`) or `FF`. The song ends at the last row that has any chain.

## Chains

128 chains of 16 steps. Each step is a phrase id (`00-FE`, or `FF` for an empty step) and a
transpose byte in a separate table. An empty step can still hold a transpose value. LSDj shows the
transpose as hex: semitones, signed (`0C` = +12, `F4` = -12). Measured on PU and WAV: it moves notes,
notes without an instrument and `L` targets, also while a table plays an arp.

## Phrases

255 phrases of 16 steps. Each step has four bytes, each in its own table: note, instrument,
command and command value.

### Notes

`00` is "no note". For other values `n`, what LSDj shows depends on the channel the phrase plays on:

| Channel | Shown as | Example |
| --- | --- | --- |
| PU1, PU2 | note name `(n-1) % 12`, octave `(n-1) / 12 + 2` | `1B` → `D 4` |
| WAV | the same, one octave lower: octave `(n-1) / 12 + 1` | `03` → `D 1` |
| NOI | `n-1` in hex | `36` → `35` |
| WAV with a kit instrument | sample `n-1` of the kit (assumed, not checked against the sample names) | LSDj shows the sample name from the ROM's kit data; the analyzer shows `kXX` |

Note names: `C  C# D  D# E  F  F# G  G# A  A# B`. Octaves are shown as one hex digit.

**Pitch (measured from audio).** Equal temperament, and the names are scientific pitch:

| Channel | Sounds at | Examples |
| --- | --- | --- |
| PU1, PU2 | MIDI `n + 35`, Hz = 440 × 2^((n − 34) / 12) | `01` = C2 = 65.4 Hz, `25` = C5 = 524 Hz; the top runs slightly sharp (`49`: 4228 instead of 4186 Hz) |
| WAV | MIDI `n + 23` for a wave frame holding one period of the waveform | `01` = 32.7 Hz, `25` = 262 Hz |
| NOI | brightness, not pitch: see [Noise notes](#instruments-in-phrases) below | `20`: 1024 Hz noise clock, `30`: 16 384 Hz, `3C`: 524 288 Hz |

**Noise notes** set the noise register NR43 (measured by reading the sound chip's state while LSDj plays; instrument with PITCH FREE). The
noise generator's clock is 262144 / r / 2^s Hz, s = high digit, r = low digit (0 counts as 0.5).
It rises from note `01` to `3C` and starts again at `3D` (DF):

| note:NR43 |
| --- |
| `01`:D7 `02`:D6 `03`:D5 `04`:D4 `05`:C7 `06`:D3 `07`:C5 `08`:D2 `09`:B7 `0A`:C3 `0B`:B5 `0C`:D1 |
| `0D`:A7 `0E`:B3 `0F`:A5 `10`:D0 `11`:97 `12`:A3 `13`:95 `14`:C0 `15`:87 `16`:93 `17`:85 `18`:B0 |
| `19`:77 `1A`:83 `1B`:75 `1C`:A0 `1D`:67 `1E`:73 `1F`:65 `20`:90 `21`:57 `22`:63 `23`:55 `24`:80 |
| `25`:47 `26`:53 `27`:45 `28`:70 `29`:37 `2A`:43 `2B`:35 `2C`:60 `2D`:27 `2E`:33 `2F`:25 `30`:50 |
| `31`:17 `32`:23 `33`:15 `34`:40 `35`:07 `36`:13 `37`:05 `38`:30 `39`:03 `3A`:20 `3B`:10 `3C`:00 |

### Instruments in phrases

An instrument id (`00-3F`) or `FF`. `FF` means "keep the instrument from an earlier step".

**A note without an instrument number doesn't retrigger** (measured): only the pitch changes. The
volume envelope goes on where it was, and on WAV the synth's frames go on too. A note *with* an
instrument number restarts everything. So leaving the instrument out is LSDj's legato.

### Commands

The command id is an index into LSDj 9's alphabetical command list, B included:

| id | 00 | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 0A | 0B | 0C | 0D | 0E | 0F | 10 | 11 | 12 | 13 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| cmd | none | A | B | C | D | E | F | G | H | K | L | M | O | P | R | S | T | V | W | Z |

The table screen showed all of A to T in order (ids 01-10), plus E, L, V on the phrase screen. The
value byte is the command's parameter (`L` with value `30` shows as `L30`). When the command is
`00`, the value byte can still hold an old value; the analyzer ignores it then. LSDj draws some
values as pictures: `O` (output) as `L`/`R`, `W` (pulse width) as a wave icon.

`A` starts a table: `A08` plays table 08. What each command does is in LSDj's manual; this document
only covers how commands are stored, plus these, measured from audio at 125 BPM:

| Command | Measured |
| --- | --- |
| `Exy` | writes the Game Boy's hardware volume envelope: x = new volume, y bit 3 = direction (1 up, 0 down), y bits 0-2 = pace, one volume step per pace/64 s (0 = hold). `E84`: 8, then −1 every ~60 ms; `E80`: 8 held; `E0F`: 0, rising every 110 ms; `E00`: silent. A fade from x to 0 takes x × pace × 15.6 ms (at most 1.64 s). On a later row it takes over from the instrument's own envelope for the rest of the note, whichever step that is in |
| `Kxx` | kills the note after xx ticks: `K00` at the step's start, `K02` 40 ms later |
| `Lxx` | slides to the step's note without retriggering, from wherever the pitch is, in a fixed time whatever the interval: about xx / 6.9 ticks (`L10` 2, `L20` 4-5, `L40` 9, `L60` 14); up to `L03` at once |
| `Pxx` | slides until told otherwise, PITCH on FAST: `01-2F` up, `FF-D1` down at the same speeds, semitones per tick: `01` 0.03 `02` 0.06 `04` 0.11 `06` 0.22 `08` 0.34 `0A` 0.50 `0C` 0.66 `10` 1.11 `14` 1.66 `18` 2.33 `1C` 3.10 `20` 4.05 `28` 6.16 `2F` 8.48. `P00` stops it and keeps the pitch; a note with an instrument number stops it too, one without doesn't |
| `Gxx` | groove xx from this step on, only for the channel it stands on; steps of 3 to 40 ticks were tried |
| `E00-E03` on WAV | the wave plays at 0, 25, 50, 100 %; a new note is back at 100 %. Other values tried (`10`-`F0`) were silent |
| `Vxy` | vibrato, with the instrument's PITCH on FAST: period about 178/(x+1) ms (`V0y` 178 ms, `V1y` 80, `V4y` 36, `V8y` 20), depth y = 1 / 4 / 8 / F about ±0.25 / 0.72 / 2.4 / 7.6 semitones. With PITCH on TICK the vibrato is much slower (`V84`: 320 ms) |
| `Mxy` | sets the Game Boy's master volume (register NR50) at once, for all channels: x = left, y = right, `0-7` (the hardware plays (n+1)/8 of full volume). `F` goes one step down (`M77`, then `MFF` → 66). What `8-E` do was not checked |
| `Dxx` | delays the step's note by exactly xx ticks |
| `Axx` next to a note | the note plays table xx instead of its instrument's (`A20`: none). The next note with an instrument number has its own table again. Without a note: the table starts there |
| `Wxx` in a phrase | pulse width from there on: next to a note it replaces the instrument's, until the next note with an instrument number. A `W` in the note's table wins |
| `Fxx` on WAV | moves the wave frame that plays by xx frames (`FF` = one back), through all 256 and from `FF` on to `00`. In a table it counts on exactly that tick, also in both command columns at once; next to a note it shifts the whole sound (MANUAL and LOOP), until the next note with an instrument number |
| `Cxy` next to a note | plays the note, +x and +y semitones, one tick each, until the next note with an instrument number. `Cx0`: the note, +x; `C0y`: the note twice, then +y; `C00`: no arp. It goes on under `E`, `W`, `V`, `O`, `M`, `P00` in later steps and moves along with a note without an instrument (the arps measured on PU and WAV, the later steps on PU) |
| `Vxy` in a phrase | the vibrato goes on until the next note with an instrument number, also under a table's arp and through notes without an instrument |
| `Wxx` in a table | pulse width from that tick on: `00` 12.5%, `01` 25%, `02` 50%, `03` 75%; can change every tick, no retrigger |
| `Exy` in a table (pulse) | the same as in a phrase, on exactly that tick: `EA0`, `E00`, `E80`, `E00` on four steps play levels 10, 0, 8, 0 |
| `Hxx` in a phrase | ends the phrase: steps before it play, then step xx of the next chain step plays in its slot. `H00` at step `0C` makes a 12-step phrase |
| `Hxy` in a table | hops to step y, x times (`0` = forever), and costs no time: `H00` at step 2 loops steps 0-1; `H01` hops to step 1 and stays there; `H10` hops back once, then plays on. After its last hop the `H` step itself plays for one tick with its own TSP, so a step `v` followed by a step `v` + `H(n-2)` back to it holds `v` for n ticks (3-17). It can go back over several steps too: `H47` on step A plays steps 7-9 five times in all, then step A |

## Tables

32 tables (`00-1F`) of 16 steps. Each step has six bytes, each in its own area of the memory map:
VOL, TSP (transpose), and two commands with a value each. LSDj shows them as columns
`VOL TSP CMD CMD`. A table plays when an instrument with TABLE on plays a note, or when an `A`
command starts it (in a phrase or in another table). In TICK mode it advances one step per tick
(measured: 20 ms at 125 BPM, so a table can change something on every frame), and after step
F it wraps to step 0 unless an `H` hops elsewhere. TSP is relative to the played note on every
step (not cumulative): `00 0C 00 0C…` alternates between the note and its octave.

**The two command columns run independently** (measured): TSP and the first command column share one
position, the second command column has its own. An `H` in one column doesn't move the other, so an
arp can loop every 3 ticks in the first while `W` commands loop every 10 in the second.

**VOL display:** a value whose low digit is `F` shows as `xH` (`0F` → `0H`, `FF` → `FH`); others
as hex. All-zero steps show `00 00 --- ---`. On a pulse instrument in TICK mode, VOL bytes `F0 80 40…`,
`F1 … 83` and `80` / `F0` written into steps 0-10 changed nothing in the sound (three tests).

**No allocation.** The 32 bytes at `0x2020` look like an allocation table, but they don't match:
the 9.4.2 song KRAMZZZZ marks tables 0-4 but uses 0, 1, 3, 4, 5, 6 and 8, and a song that uses tables 4
and 5 has all 32 bytes at 0. So `lsdj-info` counts a table as in use when it has steps or something
points at it (an instrument's TABLE setting, or an `A` command).

## Instruments

64 instruments of 16 bytes each, plus a 5-character name and an allocation byte (LSDj writes `01`
for used instruments). Byte 0 is the type: `0` pulse, `1` wave, `2` kit, `3` noise. All names in
the songs checked were empty (`00`); which characters LSDj accepts was not checked. The meaning of the other bytes depends on the type.
On all four types, byte 6 bit 5 (`0x20`) turns TABLE on with the table number in bits 0-4, and
byte 5 bit 3 (`0x08`) switches it from TICK to STEP.

### Pulse

| Byte | LSDj field | Encoding |
| --- | --- | --- |
| 1 | ENV. step 1 | see [Envelopes](#envelopes) |
| 2 | PU2 TSP. | hex |
| 3 | LENGTH | bit 6 (`0x40`) set: length shown as `3F - (byte & 3F)`; otherwise UNLIM |
| 4 | SWEEP | `byte & 7F`, hex |
| 5 | PITCH, vibrato, TRANSP., table mode | PITCH: `0x10` TICK, `0x40` DRUM, `0x80` STEP, none of them FAST. Bits 1-2: vibrato shape (`0` triangle, `1` saw, `2` square). Bit 0: vibrato direction (flips the shape). Bit 5 (`0x20`): TRANSP. OFF. Bit 3 (`0x08`): TABLE STEP instead of TICK |
| 6 | TABLE | bit 5 (`0x20`): on; bits 0-4: table number. Bits 6-7: no visible effect |
| 7 | WAVE, OUTPUT | bits 6-7: pulse width `0` 12.5%, `1` 25%, `2` 50%, `3` 75%. Bits 0-1: output, `0` off, `1` L, `2` R, `3` LR. Bits 2-5: no visible effect |
| 8 | CMD/RATE | hex |
| 9 | ENV. step 2 | see [Envelopes](#envelopes) |
| 10 | ENV. step 3 | see [Envelopes](#envelopes) |
| 11 | FINETUNE | hex |
| 12-15 | | no visible effect on the pulse screen |

### Noise

| Byte | LSDj field | Encoding |
| --- | --- | --- |
| 1, 9, 10 | ENV. steps 1-3 | as pulse, see [Envelopes](#envelopes) |
| 2 | PITCH | `00` FREE, anything else SAFE |
| 3 | LENGTH | as pulse |
| 5 | VIBRATO, TRANSP., table mode | bits 0-2 vibrato as pulse; bit 5 TRANSP. OFF; bit 3 TABLE STEP. Bits 4, 6, 7: no visible effect |
| 6 | TABLE | as pulse |
| 7 | OUTPUT | bits 0-1 as pulse |
| 8 | CMD/RATE | hex |
| 4, 11-15 | | no visible effect on the noise screen |

### Wave

Wave instruments have no envelope. They play the wave frames of a synth.

| Byte | LSDj field | Encoding |
| --- | --- | --- |
| 1 | VOLUME | bits 5-6, the Game Boy's wave output level: `0` → 0, `1` → 3 (loudest), `2` → 2, `3` → 1 |
| 2 | LOOP POS | bits 0-3; shown as `max(0, (byte2 & F) - (byte10 & F))` |
| 3 | SYNTH / WAVE | bits 4-7: synth `s`, frames `s0-sF`. In MANUAL: the whole byte is the WAVE frame (`00-FF`) |
| 5 | PITCH, vibrato, TRANSP., table mode | as pulse |
| 6 | TABLE | as pulse |
| 7 | OUTPUT | bits 0-1, shown after VOLUME (`3/LR`) |
| 8 | CMD/RATE | hex |
| 9 | PLAY | `0` MANUAL, `1` ONCE, `2` LOOP, `3` PINGPONG, `4` RESYNC. In MANUAL, SPEED, LENGTH and LOOP POS show as `-`; in ONCE, LOOP POS shows `-` |
| 10 | LENGTH | `F - (byte & F)`; bits 4-7: no visible effect |
| 11 | SPEED | `(byte + 4) & FF`, hex: `FD` → 01, `FE` → 02, `00` → 04 |
| 12 | FINETUNE | signed: `80` shows as `-80` |
| 4, 13-15 | | no visible effect on the wave screen |

**Which frames play** (measured for all 16 lengths by reading the sound chip's state). LENGTH `L` plays `L+1` frames spread
evenly over all 16, not the first `L+1`:

```
frame(i) = floor(i * 255 / L) >> 4       for i = 0 .. L          (L = 0: only frame 0)
L = F: 0 1 2 … F    L = D: 0 1 2 3 4 6 7 8 9 B C D E F    L = 7: 0 2 4 6 9 B D F    L = 3: 0 5 A F    L = 1: 0 F
```

LOOP POS (as shown) is a step in that sequence. ONCE plays steps 0..L and then stays silent. LOOP
plays 0..L, then repeats from LOOP POS to L. PINGPONG plays 0..L, then bounces between L and LOOP
POS (the turning frames play once). RESYNC behaved like PINGPONG on one held note; how it differs
on new notes was not tested. SPEED (as shown) is song ticks per frame, a tick being 1/24 of a beat,
so frame time depends on the tempo: SPEED 04 at 130 BPM ≈ 77 ms per frame. The changes come up to half a
tick late; an `F` command in a table is exact. With LOOP POS = LENGTH, LOOP holds the last frame.

**Every change of frame restarts the waveform**, also when the new frame is the same as the old one
(measured). A frame that is held (MANUAL, or the end of a LOOP as above) doesn't restart, so low notes
sound cleaner with few changes.

Verified example: LSDj showed instrument `1F` with SYNTH 9, and the synth screen showed SYNTH 9
using waves `90-9F`. Kits do not use synths.

### Kit

| Byte | LSDj field | Encoding |
| --- | --- | --- |
| 1 | VOLUME | as wave |
| 2 | KIT (first kit), SPEED | bits 0-5: kit, shown as `+1` (`00` → `01`); bit 6 (`0x40`): SPEED 0.5X instead of 1X |
| 3 | LEN (first kit) | `00` ALL, else hex |
| 5 | PITCH, vibrato, LOOP | `0x10` TICK, `0x80` STEP, none FAST; bits 0-2 vibrato as pulse; bit 6 (`0x40`): LOOP on for the first kit, bit 5 (`0x20`): for the second; bit 3 TABLE STEP |
| 6 | TABLE | as pulse |
| 7 | OUTPUT | bits 0-1, shown after VOLUME |
| 8 | FINETUNE | hex |
| 9 | KIT 2 | bits 0-5, shown as `+1` |
| 10 | CLIP | LSDj shows `?` and four digits, the first two being this byte (`01` → `?0100`) |
| 11 | LEN (second kit) | `00` ALL, else hex |
| 12, 13 | OFFSET | first / second kit, hex |
| 4, 14, 15 | | no visible effect on the kit screen |

**Kit names** come from the ROM: kit `n` (shown as `n+1`) is the `n`-th 16 KB bank of the ROM that
starts with the bytes `60 40`, and its name is the 6 bytes at offset `0x52` of that bank. Checked
against LSDj's screen for kits 01 TR-606, 02 TR-707, 04 TR-808 and 16 KRATZ in a 9.4.2 ROM with 22
kits.

### Envelopes

Pulse and noise instruments have a volume envelope of up to three steps, in bytes 1, 9 and 10. LSDj
shows them as `ENV. F6/47/81` and draws a graph below. Each byte is a **level** (high nibble, `0-F`)
and a **speed** (low nibble):

- The note starts at step 1's level.
- Each step slides from its own level to the next step's level at its speed. After step 3 the
  volume slides to 0.
- Speed `0` means: hold this level for the rest of the note. Steps after it don't matter; LSDj
  shows them as `--`. When step 3's level is 0, LSDj shows its speed as `-`.

Examples:

| ENV. | Shape |
| --- | --- |
| `F0/--/--` | F, held |
| `F8/00/--` | F, falling to 0 in 0.63 s |
| `F4/80/--` | F, quick drop to 8, held at 8 |
| `0F/F0/--` | slow rise from 0 to F (4.8 s), held |
| `48/F8/40` | 4, rise to F, fall back to 4, held |
| `F6/47/81` | F, fall to 4, rise to 8, quick drop to 0 |

The speed is a **rate**: every volume step (one level up or down) takes the same time, whichever
direction and level. Measured from audio, independent of the tempo:

| speed | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | A | B | C | D | E | F |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ms per step | 2.8 | 5.6 | 8.4 | 11.2 | 16.7 | 22.3 | 30.7 | 41.9 | 55.8 | 75.3 | 100.5 | 133.9 | 178.6 | 240 | 321 |
| ticks (360 Hz) | 1 | 2 | 3 | 4 | 6 | 8 | 11 | 15 | 20 | 27 | 36 | 48 | 64 | ~86 | ~115 |

The volume moves in whole steps, one after each of these times; the first one comes 1-3 ms early (about one 360 Hz tick: the envelope's
clock is already running when the note starts). Measured from the sound chip's state (gbapu, swm2lsdj 2026-12-22). Between two equal levels a slide
takes no time.

So a slide from F to 0 takes 15 steps: 42 ms at speed 1, 0.63 s at speed 8, 4.8 s at speed F.
LSDj's graph shows this to scale, about 21.4 ms per column (64 columns ≈ 1.37 s), and shrinks
envelopes that are longer.

## Synths and wave frames

16 synths with 16 settings bytes each at `0x3EB2`. A synth nobody has touched holds:

```
00 00 00 00 00 10 FF 00 00 10 FF 00 00 00 00 00
```

The analyzer compares against this to tell "changed" synths from default ones: a free synth with
changed settings may be a sound shaped earlier and forgotten.

Wave frames start at `0x6000`: 256 frames of 16 bytes. A frame is 32 samples of 4 bits, high
nibble first. Synth `s` owns the 16 frames `s0-sF`, so synth 9 uses frames `90-9F` at
`0x6000 + 0x90 * 16`. Plotting synth 9's frames matched the settings LSDj showed for it (clipped,
pinched saw). The frames are what plays: LSDj played frames written straight into a save as they
were, without regenerating them from the synth settings.

## Writing a save

Everything above is enough to build a working song, but only part of it was tested in the writing
direction. This is what is known to work, and the safe way to do it.

**Known to work** (every screen probe and audio test for this document did it): take a `.sav` that
LSDj 9.4.2 wrote, change bytes of the working song (`0x0000-0x7FFF`), and boot LSDj with it. LSDj
uses the working song straight from SRAM: it showed and played the changed instruments, tables,
song rows, chains, phrases, tempo and wave frames. There is no checksum. Wave frames written
directly were played as written.

**The safe recipe:**

1. Start from a save LSDj 9.4.2 wrote, ideally one where you made a new empty song in LSDj (an
   empty working song). Building the 128 KB from zeros was not tried: LSDj's file system in the
   second 32 KB, and its `jk` marker, may make LSDj treat a blank file as uninitialized.
2. Change only the working song. Leave `0x8000-0x1FFFF` (file table, saved songs) as it is, or use
   a 32 KB `.srm` for carts that save only the working song.
3. Keep the `rb` markers at `0x1E78`, `0x3E80` and `0x7FF0`, and the format byte `0x7FFF` = `16`.
4. Use LSDj's empty values for everything you don't fill: song cell `FF`; chain step phrase `FF`
   with transpose `00`; phrase step note `00`, instrument `FF`, command `00`, value `00`; table
   step all `00`.
5. Mark what you use as allocated: the chain and phrase bitmaps (`0x3EA2`, `0x3E82`) and the
   instrument byte at `0x2040 + i` (`01`). LSDj's own saves always match their contents. Whether
   LSDj plays unallocated items was not tested; without the mark it may also hand the slot out as
   free and overwrite it.
6. For instruments, copy one LSDj wrote of the same type and change the fields from the tables
   above. Bytes with "no visible effect" still hold values in real songs (byte 14 is often `F3`);
   keeping them as LSDj wrote them is safest.
7. Wave sounds: write the 16 frames of a synth (`0x6000 + s * 0x100`) and point a wave instrument
   at the synth. Leave the synth settings alone: if someone later changes them in LSDj, LSDj
   recalculates that synth's frames (and asks first if they were edited by hand).
8. Tempo is `0x3FB4` in BPM. Grooves were not checked on LSDj's groove screen, but `0x1090` holds
   32 × 16 bytes, and in all four songs checked all 32 grooves are `06 06` followed by `00`s:
   most likely 6 ticks per step. A tick is 1/24 of a beat (measured from wave SPEED), so that makes
   a step a 16th note. Keep the grooves as LSDj wrote them.

Then check the result the way this document was checked: boot it headless (`tools/lsdj_probe.py`
with gbshot) and look at LSDj's screens, or record the audio.

## Not decoded yet

These are open, and should be checked against LSDj before the code relies on them:

- **What table VOL steps do** to the sound (the display rule is known; three tests heard no effect).
- **Synth settings fields.** Volume start/end look like bytes 5 and 9, cutoff like bytes 6 and 10.
  Not confirmed. LSDj also keeps a per-synth "waves edited by hand" flag (older format docs put
  2 bytes at `0x3FC4`); not checked.
- **RESYNC** on retriggered notes, and kit CLIP's other digits.
- **Saved song slots.** The compressed songs in a 128 KB `.sav`.
- **Grooves, song settings, bookmarks** and the other gaps in the memory map. Hints from older
  format docs (liblsdj), not checked: bookmarks `0x0FF0`, grooves `0x1090` (32 × 16), speech words
  `0x1890` and their names `0x1DD0`, settings from `0x3FB2` (work time, then tempo `0x3FB4`, which is
  verified), wave synth overwrite locks `0x3FC4`. Every offset in the verified map above matches
  that layout, which makes these likely, but not certain.
- **The file system** in the second 32 KB (see [Files](#files)).
- **Settings outside the song data that change playback:** the same song on two base saves
  played slightly differently (on WAV); which bytes matter is
  unknown (synth settings? project settings?).
