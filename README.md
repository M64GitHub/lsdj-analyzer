# lsdj-analyzer

A read-only analyzer for [LSDj](https://www.littlesounddj.com) songs. Long LSDj songs run out of
chains, phrases and instruments. `lsdj-info` shows what is free, what takes a slot but is never
heard, and where you did the same work twice. It also lets you browse the song from song to chain
to phrase to instrument, and see where anything is used.

It comes as a terminal command and as a self-contained HTML page with an LSDj look, which can stay
live while you edit the song in an emulator.

![The HTML page: song memory map, report, LSDj-style SONG, CHAIN, PHRASE, INSTR (with its envelope) and TABLE panes, and WHERE](docs/screenshot.png)

- **Read-only.** It never writes to your save.
- **No dependencies.** One Python 3 file, standard library only. The page has no external files.
- **Tested with LSDj 9.4.2.** The format facts are in [docs/FORMAT.md](docs/FORMAT.md).

## What it finds

- **Free slots**: chains, phrases, instruments and synths, as ranges you can use (`free: 06-0F 17-2F`).
- **Taking a slot, never heard**: instruments in no phrase, chains not in the song, phrases in no
  chain, and things only used by phrases or chains the song never plays. Empty chains and phrases
  that are still allocated.
- **Duplicates**: instruments with identical settings, phrases that sound the same (also when they
  only differ by using identical instruments), chains that sound the same.
- **Same notes, different sound**: phrases with the same notes but another instrument or other
  commands. Often a phrase was copied to try a new instrument, and both stayed.
- **Instruments on another channel type**, e.g. a pulse instrument played on NOI.
- **Synths**: which wave instrument uses which synth, which synths are free, and which free synths
  have changed settings (a sound shaped earlier and forgotten?).
- **Tables**: which instruments and `A` commands start each table, free tables, tables nothing
  starts, and instruments whose TABLE points at an empty table.
- **Instrument settings**, decoded like LSDj's instrument screen, for pulse, wave, kit and noise.
  Envelopes as a graph in real time, wave instruments as the frames they play, kits with their
  names (read from the ROM next to the save).

## Install

```sh
git clone https://github.com/M64GitHub/lsdj-analyzer.git
ln -s "$PWD/lsdj-analyzer/lsdj_info.py" ~/bin/lsdj-info    # any folder on your PATH
```

Needs Python 3. Or run it as `python3 lsdj_info.py …`. Keep `lsdj_view.html` next to
`lsdj_info.py`: the `html` command uses it as the template.

## Usage

```
lsdj-info FILE                 report: usage, instruments, unused stuff, duplicates
lsdj-info FILE song            song table
lsdj-info FILE chain XX        one chain (hex id, as in LSDj)
lsdj-info FILE phrase XX       one phrase
lsdj-info FILE instr XX        one instrument: settings and where it is used
lsdj-info FILE phrases         every phrase: which chain/step, which song rows and channel
lsdj-info FILE chains          every chain: its phrases, which song rows and channel
lsdj-info FILE synths          the 16 synths: wave range, which wave instruments use them, free ones
lsdj-info FILE table XX        one table (00-1F): its steps, and which instruments / A commands use it
lsdj-info FILE tables          every table in use: instruments, A commands, heard or not
lsdj-info FILE html [OUT]      interactive page (default: FILE without extension + .lsdj.html)
lsdj-info FILE html --watch    same, rebuilt whenever FILE changes; the open page reloads itself
```

`FILE` is a 128 KB `.sav` (emulators like SameBoy or BGB, carts with 128 KB SRAM) or a 32 KB `.srm`
(flash carts that save only 32 KB). The analyzer reads the **working song**, the one LSDj has
loaded. Songs stored in the file's save slots are not read yet.

Ids are hex, as in LSDj: `lsdj-info song.sav phrase 1A`.

## The HTML page

```sh
lsdj-info song.sav html && open song.lsdj.html
```

The page is one file, styled like the original Game Boy, with LCD panes in its four greens:

- **Song memory**: every chain, phrase and instrument slot as a cell: heard, in use but never heard,
  empty but taking a slot, free, or a twin of another instrument. Click a cell to open it.
- **LSDj screens**: SONG, CHAIN, PHRASE, INSTR and TABLE panes that look like LSDj's. Click a
  chain in the song to open it, a phrase in the chain, an instrument in the phrase, its TABLE
  setting or an `A` command to open the table. Type an id into a pane's title or step with the
  arrows.
- **Instruments** show LSDj's settings. Pulse and noise envelopes (`ENV. F6/47/81`) are drawn as
  volume over time, with the timing measured from LSDj itself. Wave instruments show their synth's
  16 frames as a wavetable, with the frames LENGTH and LOOP POS actually play, and the time per
  frame at the song's tempo.
- **WHERE**: for the selected chain, phrase, instrument or table, every chain, step and song row
  it plays in, per channel. LSDj can't jump from a phrase to the chains that use it; this can.
- **Tabs**: the report, and lists of instruments, phrases, chains, synths and tables with filters
  (by type, by id, only never heard, hide empty). Synths show previews of their 16 wave frames.

Everything you select is kept in the URL, so back and forward work and any view can be bookmarked.

### A wave instrument

<img src="docs/wave-instrument.png" width="480" alt="The LSDj screens of the page with wave instrument 1F selected: its settings, the 16 frames of synth 9 drawn as a wavetable, and WHERE listing every phrase, chain and song row that plays it">

Instrument 1F, a PINGPONG wave instrument on synth 9. Its 16 wave frames are stacked from frame 0
in front to frame F at the back. With LENGTH F it plays all 16, then bounces back to frame 9, the
LOOP POS (drawn thicker): 25 ms per frame at the song's 200 BPM. WHERE lists every phrase, chain
and song row that plays it, and TABLE would show its table if it had one.

### Live mode

```sh
lsdj-info song.sav html --watch
```

Keeps the page up to date while you edit in an emulator: every time the emulator writes the save,
the page is rebuilt and the open page reloads itself, keeping its scroll positions. Click the
**live** LED to pause; a change then only shows a "Song changed: reload" button. Ctrl-C stops the
watcher, and the page stays as it is. Tested in Chrome.

## How it works

`lsdj_info.py` reads the first 32 KB of the save into a `Song` model: song rows, chains, phrases,
instruments, tables, synths and the allocation tables. It follows the song from rows to chains to phrases
to instruments to work out what is heard. All analysis happens in Python; for the page,
`to_json()` writes the results into `lsdj_view.html` (CSS and JS in one file), and the JS only
displays them.

## Format documentation

[docs/FORMAT.md](docs/FORMAT.md) describes the parts of the LSDj save format this tool reads: the
memory map of the working song, how notes, commands, instruments, synths and wave frames are
stored, and what is not decoded yet. Every fact in it was checked against LSDj 9.4.2 itself:
`tools/lsdj_probe.py` writes test bytes into a copy of a save, boots LSDj headless with
[gbshot](https://github.com/M64GitHub/lsdj-album) and screenshots the instrument or table screen,
so a field can be matched to its byte. Timings (envelope steps, wave frames) were measured from
gbshot's audio recording of LSDj playing a test note, commands and tables also by reading the sound chip's state while LSDj plays.

## Plans

- What table VOL steps do, and the synth settings.
- Read the saved songs in a `.sav`'s slots, not only the working song.
- Maybe a terminal UI.
- Editing: copy instruments and phrases, reorganize, free up slots. Editing will always write a new
  file and never change the original.

## License

MIT, see [LICENSE](LICENSE). LSDj is made by Johan Kotlinski; this project is not affiliated with it.
