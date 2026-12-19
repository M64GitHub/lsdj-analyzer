# lsdj-analyzer — notes for Claude

Read-only analyzer for LSDj songs. `lsdj_info.py` (Python 3, stdlib only) is the `lsdj-info`
command (symlinked from `~/bin`). It reads the working song: the first 32 KB of a 128 KB .sav, or a
32 KB .srm from the Everdrive clone cart. Usage is in the module docstring.

Plans (from the user): a self-contained HTML version (filtering, song → chain → phrase browsing),
maybe a movy/Zig TUI later (like kr8, qartz), and later editing (copy/paste instruments, notes,
reorganizing). Editing must always write a NEW file and never touch the original: the user's songs
exist only in these saves.

Public repo: github.com/M64GitHub/lsdj-analyzer (MIT; history starts fresh on 2026-12-19). `README.md` is for users, `docs/FORMAT.md`
documents the save format for others: when a format fact changes or gets verified, update it there
too (only verified facts go in its main sections; guesses go under "Not decoded yet"). Never commit
songs, ROMs or generated pages (`.gitignore` covers .sav .srm .gb *.lsdj.html *.live.js). The user's
songs are in `~/chiptune/lsdj/savs/signalzk-2026/`. KRAMZZZZ is the user's reference song made in
LSDj 9.4.2; the latest copy is `bak/krampustanz-2026-12-05-liveact.sav` (krampustanz.sav itself may
hold another working song, e.g. CHIPTST3).

## HTML viewer

`lsdj-info FILE html [OUT]` fills `lsdj_view.html` (template: CSS + JS, no external files) with
`to_json()` data at the `/*__DATA__*/null` placeholder. All analysis stays in Python and the JS only
displays it. State lives in the URL hash (`#c=0A&p=0B&i=05&tb=03&r=02.3&f=i&t=instr`: chain, phrase,
instrument, table, song cursor row.col, focus (c/p/i/tb), tab), so back/forward works, and
screenshots of any state are easy:

    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --hide-scrollbars \
      --virtual-time-budget=3000 --window-size=1600,1100 --screenshot=out.png "file:///…/x.lsdj.html#i=05"

`--virtual-time-budget` waits for the memory-map boot animation. To test interaction, add a
`<script>` before `</body>` in a scratch copy that types or clicks (dispatch `input`/`keydown`
events, `.click()`), reads the global `S` state and writes it to a `data-test` attribute; then run
`--dump-dom` and grep it. Top-level `let S` is visible to that second script. Chrome won't make a window
narrower than about 500px, so test phone width with an iframe of width 390. Design: DMG body
(case grey, slate bezel with the big bottom-right radius, logo navy title), LCD panes in the 4 DMG
greens, LED red only for waste, A/B magenta only for selection. Test with a song where one chain
plays nearly everywhere (krampustanz phrase 04, cart1 chain 04): long WHERE lines once blew up the
layout; `.where { contain: inline-size }` fixes that. Pane layout is a grid: SONG CHAIN PHRASE in
row 1, WHERE under them, INSTR + TABLE stacked in a right column (`grid-template-rows: auto 1fr`,
or the tall right column pushes WHERE down). The INSTR pane draws from `instr[i].view` (Python's
`decode_instr`): `fields` [label, text, icon?], `env` (points in ms), `wave` (seq, loopstep,
frameMs), `table`. Kit names need the ROM next to the save (`song.gb` for `song.sav`).

Live mode (`html --watch`): polls the .sav mtime every second. It skips files that don't parse
(SameBoy mid-write) and unchanged songs (sha1 of the 32 KB). Then it writes the page and after it
`<page>.live.js` (`lsdjLive("<version>")`), both atomically. The page loads that file every 1.5 s
with a `<script>` tag (fetch can't read file://) and reloads when the version differs. Clicking
the LED pauses that: a change then only shows a "Song changed: reload" button. The paused state is
in sessionStorage, so it survives manual reloads. Song/WHERE pane scroll positions are saved on
`pagehide` and restored after a reload of the same view, so reloads don't jump to the cursor.
Each check uses a never-repeating URL (`?<Date.now()>-<n>`): with `?0`, `?1`… the user's browser
answered from its cache after a reload, the page saw an old version and kept saying "changed".
Guard: the page reloads by itself only once per new version (sessionStorage `lsdj-reloaded-for:`);
if it's still old after that, it shows the button instead of looping.
Tested in Chrome only. The watcher reads the template on every rebuild, so template changes reach
a running watcher without a restart. Testing traps: a live.js whose version never matches reloads forever (headless Chrome
then never finishes); macOS has no `timeout`, so run Chrome from Python with
`subprocess.run(timeout=)`.

## Format facts (LSDj 9.4.2, verified 2026-11-23 and 2026-12-16)

Checked against LSDj's own screens. gbshot (in `~/space/64/gbdev/lsdj-album/tools/gbshot`) boots the
ROM headless with `<rom>.sav` next to it. Navigate with `SELECT:f RIGHT:f+2` (song → chain → phrase)
and `DOWN:f` / `RIGHT:f`. gbshot writes the .sav back on exit, so always run it on copies.

- Offsets: see the constants at the top of `lsdj_info.py`. The allocation tables (chains, phrases,
  instruments) matched the actual song contents 100%.
- Instrument byte 0 = type: 0 pulse, 1 wave, 2 kit, 3 noise (matches the channels they're used on).
  All four types are fully mapped (2026-12-16, byte sweeps with `tools/lsdj_probe.py`); the byte
  tables are in docs/FORMAT.md and the code in `decode_instr`. Pulse and noise have a 3-step
  envelope in bytes 1/9/10 (level nibble + speed nibble, speed 0 = hold, after step 3 it slides to
  0). Envelope speed = ms per volume step (`ENV_MS`, measured from audio, tempo-independent). Wave:
  LENGTH L plays L+1 frames spread over 16 (`(i * 255 // L) >> 4`, all 16 lengths measured), LOOP POS is a step in that
  sequence, SPEED = song ticks (1/24 beat) per frame. Kit names: n-th ROM bank starting `60 40`,
  name at 0x52. Format version byte 0x7FFF = 0x16 (9.3.9 and 9.4.2); tempo at 0x3FB4.
- Tables (verified): VOL 0x1690, TSP 0x3480, CMD1/VAL1 0x3680/0x3880, CMD2/VAL2 0x3A80/0x3C80, 32 x 16.
  VOL with low digit F displays as `xH`. 0x2020 is NOT a usable table allocation (KRAMZZZZ marks
  0-4 but uses 0 1 3 4 5 6 8; CHIPTST3 marks none); tables count as used by content or references.
- `tools/lsdj_probe.py run ROM SAV OUT NAME[:CH]=HEX...` patches instrument 03 in a copy, boots
  LSDj with gbshot and screenshots the instrument screen; `diff` shows only the rows that changed vs
  a base run. That's the way to verify an instrument field. `@SELECT+RIGHT` goes on to the table
  screen, `!OFF=HEX` pokes bytes, `run --wav FRAMES` records audio. sheet/diff/env need Pillow: use
  `/opt/homebrew/bin/python3.14` (Homebrew's default python3 has no PIL).
- Audio recipe (timings): in a copy, set every song cell to FF, then chain 10 on row 0 of the channel
  under test; chain 10 = phrase 10 + FF; phrase 10 = one note on step 0 with instrument 03, nothing
  else; tempo 0x3FB4 = 0x28 (40 BPM) for long notes; `gbshot ROM OUT 620 - START:200 --wav=a.wav`;
  then peak-to-peak per 1 ms window of the left channel, quantized to 16 levels.
- Notes: 0 = none. PU: n → name (n-1)%12, octave (n-1)//12 + 2 (0x1B = "D 4"). WAV is one octave
  lower (0x03 = "D 1"). NOI shows n-1 in hex (0x36 = "35"). Kits show sample names in LSDj (sample
  names in the kit banks not decoded yet); the tool shows `kXX`.
- Command ids are alphabetical including B: `-ABCDEFGHKLMOPRSTVWZ` (H = 8). Ids 01-10 (A-T) shown
  in order on the table screen, plus V. `A` starts table <value>.
- Phrases can mix instrument types and be played on any channel (krampustanz phrase 02 has noise
  instruments on PU1). A phrase's display channel comes from where the song plays it.
- Synths: a wave instrument's (type 1) synth = byte 3 >> 4. LSDj's screen showed INSTR 1F → SYNTH 9,
  and the synth screen showed SYNTH 9 → WAVE 90-9F. Synth params at 0x3EB2 (16 x 16 bytes). Untouched
  synths have `00 00 00 00 00 10 FF 00 00 10 FF 00 00 00 00 00` (DEFAULT_SYNTH). Wave frames at
  0x6000: frame n = 16 bytes = 32 4-bit samples, high nibble first; plotting synth 9's frames matched
  LSDj's settings (clipped, pinched saw). Kits (type 2) don't use synths. Individual synth parameter
  fields are not mapped yet; volume start/end look like bytes 5/9 and cutoff 6/10.
- Saved song slots (compressed) are not read yet. `lsdj-album/tools/lsdj_song_info.py` has a
  decompressor to start from.
