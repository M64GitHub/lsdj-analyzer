#!/usr/bin/env -S python3 -I
"""lsdj-info: read-only analyzer for the LSDj working song in a .sav (128 KB) or .srm (32 KB).

usage:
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
"""
import hashlib
import html
import json
import os
import sys
import time
from collections import defaultdict

# ---- LSDj 9.x working song: offsets into the first 32 KB (verified, see CLAUDE.md) ----
PHRASE_NOTES = 0x0000   # 255 phrases x 16 steps, 0 = no note
SONG         = 0x1290   # 256 rows x 4 channels, chain id or FF
INSTR_NAMES  = 0x1E7A   # 64 x 5 chars
INSTR_ALLOC  = 0x2040   # 64 bytes, nonzero = in use
CHAIN_PHR    = 0x2080   # 128 chains x 16 steps, phrase id or FF
CHAIN_TSP    = 0x2880   # 128 chains x 16 steps, transpose
INSTR_PARAMS = 0x3080   # 64 instruments x 16 bytes, byte 0 = type
PHRASE_ALLOC = 0x3E82   # bitmap (LSB first), 255 phrases
CHAIN_ALLOC  = 0x3EA2   # bitmap (LSB first), 128 chains
PHRASE_CMD   = 0x4000   # 255 x 16, command id
PHRASE_VAL   = 0x4FF0   # 255 x 16, command value
PHRASE_INSTR = 0x7000   # 255 x 16, instrument id or FF
SYNTH_PARAMS = 0x3EB2   # 16 synths x 16 bytes
WAVE_FRAMES  = 0x6000   # 256 frames x 16 bytes (32 4-bit samples); synth s = frames s0-sF
TABLE_VOL    = 0x1690   # 32 tables x 16 steps each, for VOL, TSP, CMD1 + value, CMD2 + value
TABLE_TSP    = 0x3480
TABLE_CMD1, TABLE_VAL1 = 0x3680, 0x3880
TABLE_CMD2, TABLE_VAL2 = 0x3A80, 0x3C80
TEMPO        = 0x3FB4   # BPM (0x82 = 130, as LSDj shows it)
FORMAT_VERSION = 0x7FFF # 0x16 in LSDj 9.3.9 and 9.4.2 saves; everything here was verified with 0x16
KNOWN_FORMAT = 0x16
RB_MARKERS   = (0x1E78, 0x3E80, 0x7FF0)
EMPTY = 0xFF
# settings of a synth nobody touched (7 of krampustanz's synths have exactly these, none in use)
DEFAULT_SYNTH = bytes([0, 0, 0, 0, 0, 0x10, 0xFF, 0, 0, 0x10, 0xFF, 0, 0, 0, 0, 0])

TYPES = ("pulse", "wave", "kit", "noise")
CHANNELS = ("PU1", "PU2", "WAV", "NOI")
CMDS = "-ABCDEFGHKLMOPRSTVWZ"   # LSDj 9 command ids are alphabetical incl. B (H = 8)
NOTE_NAMES = ("C ", "C#", "D ", "D#", "E ", "F ", "F#", "G ", "G#", "A ", "A#", "B ")

# envelope: ms per volume step for speed 1-F (0 = hold), measured from LSDj 9.4.2's audio; these are
# 1 2 3 4 6 8 11 15 20 27 36 48 64 ~86 ~115 ticks of its 360 Hz timer, and don't depend on the tempo
ENV_MS = (0, 2.8, 5.6, 8.4, 11.2, 16.7, 22.3, 30.7, 41.9, 55.8, 75.3, 100.5, 133.9, 178.6, 240.0, 320.9)
PLAY = ("MANUAL", "ONCE", "LOOP", "PINGPONG", "RESYNC")
OUTPUT = ("OFF", "L", "R", "LR")
WAVE_VOL = (0, 3, 2, 1)                 # Game Boy wave output level -> LSDj's VOLUME 0-3

COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
def bold(s): return f"\033[1m{s}\033[0m" if COLOR else s
def dim(s):  return f"\033[2m{s}\033[0m" if COLOR else s


def die(msg):
    print(f"lsdj-info: {msg}", file=sys.stderr)
    sys.exit(1)


def ranges(ids, width=2):
    """[0,1,2,5,7,8] -> '00-02 05 07-08'"""
    ids, out, i = sorted(ids), [], 0
    while i < len(ids):
        j = i
        while j + 1 < len(ids) and ids[j + 1] == ids[j] + 1:
            j += 1
        a, b = f"{ids[i]:0{width}X}", f"{ids[j]:0{width}X}"
        out.append(a if i == j else f"{a}-{b}")
        i = j + 1
    return " ".join(out) if out else "-"


def hexlist(ids):
    return " ".join(f"{x:02X}" for x in sorted(ids)) if ids else "-"


def cmd_str(cmd, val):
    """'A30', or '---' for no command (LSDj keeps old values behind a cleared command)"""
    return ((CMDS[cmd] if cmd < len(CMDS) else "?") + f"{val:02X}") if cmd else "---"


def kit_names(rom):
    """kit n (LSDj shows n+1) = the n-th ROM bank starting with 60 40; its name is at 0x52"""
    names = []
    for bank in range(len(rom) // 0x4000):
        b = rom[bank * 0x4000: bank * 0x4000 + 0x58]
        if b[0] == 0x60 and b[1] == 0x40:
            names.append(b[0x52:0x58].decode("latin-1").rstrip(" \0"))
    return names


def envelope(b1, b9, b10):
    """LSDj 9 volume envelope (pulse, noise): 3 steps of level (high nibble) + speed (low nibble).
    The note starts at step 1's level; each step slides to the next step's level at its speed, the
    last one to 0; speed 0 = hold. Returns LSDj's text and the shape as [ms, level] points."""
    st = [(b >> 4, b & 15) for b in (b1, b9, b10)]
    text = [f"{b1:02X}"]
    if st[0][1] == 0:
        text += ["--", "--"]
    else:
        text.append(f"{b9:02X}")
        text.append("--" if st[1][1] == 0 else "0-" if st[2][0] == 0 else f"{b10:02X}")
    pts, t, hold = [[0, st[0][0]]], 0.0, False
    for k, (level, speed) in enumerate(st):
        if speed == 0:
            hold = True
            break
        target = st[k + 1][0] if k < 2 else 0
        t += abs(target - level) * ENV_MS[speed]
        pts.append([round(t, 1), target])
    return {"text": "/".join(text), "pts": pts, "hold": hold, "len": round(t, 1)}


def pitch(b5, kit=False):
    """PITCH mode and vibrato (shape 0 triangle / 1 saw / 2 square, bit 0 flips it)"""
    mode = "STEP" if b5 & 0x80 else "DRUM" if b5 & 0x40 and not kit else "TICK" if b5 & 0x10 else "FAST"
    return mode, [(b5 >> 1) & 3, b5 & 1]


def table_ref(b5, b6):
    return (("STEP " if b5 & 0x08 else "TICK ") + f"{b6 & 0x1F:02X}") if b6 & 0x20 else "OFF"


def decode_instr(b, kits=None):
    """an instrument's 16 bytes as LSDj 9.4.2 shows them (verified field by field, see docs/FORMAT.md).
    fields: [label, text] or [label, text, icon] with icon ['pw', width] or ['vib', shape, dir]"""
    t, out = b[0], {}
    fx = out["fields"] = []
    table = table_ref(b[5], b[6])
    if t in (0, 3):                                   # pulse, noise
        env = out["env"] = envelope(b[1], b[9], b[10])
        fx.append(["ENV.", env["text"]])
        mode, vib = pitch(b[5])
        length = f"{0x3F - (b[3] & 0x3F):02X}" if b[3] & 0x40 else "UNLIM"
        if t == 0:
            pw = b[7] >> 6
            fx += [["WAVE", ("12.5%", "25%", "50%", "75%")[pw], ["pw", pw]], ["OUTPUT", OUTPUT[b[7] & 3]],
                   ["LENGTH", length], ["SWEEP", f"{b[4] & 0x7F:02X}"], ["PITCH", mode, ["vib"] + vib],
                   ["TRANSP.", "OFF" if b[5] & 0x20 else "ON"], ["PU2 TSP.", f"{b[2]:02X}"],
                   ["FINETUNE", f"{b[11]:02X}"], ["CMD/RATE", f"{b[8]:X}"], ["TABLE", table]]
        else:
            fx += [["OUTPUT", OUTPUT[b[7] & 3]], ["LENGTH", length], ["PITCH", "SAFE" if b[2] else "FREE"],
                   ["VIBRATO", "", ["vib"] + vib], ["TRANSP.", "OFF" if b[5] & 0x20 else "ON"],
                   ["CMD/RATE", f"{b[8]:X}"], ["TABLE", table]]
    elif t == 1:                                      # wave: plays the frames of a synth
        mode, vib = pitch(b[5])
        play = b[9]
        fine = f"-{0x100 - b[12]:02X}" if b[12] & 0x80 else f"{b[12]:02X}"
        fx += [["VOLUME", f"{WAVE_VOL[(b[1] >> 5) & 3]}/{OUTPUT[b[7] & 3]}"], ["PITCH", mode, ["vib"] + vib],
               ["TRANSP.", "OFF" if b[5] & 0x20 else "ON"], ["FINETUNE", fine], ["CMD/RATE", f"{b[8]:X}"],
               ["PLAY", PLAY[play] if play < len(PLAY) else "?"]]
        w = out["wave"] = {"play": play, "start": b[10] & 15, "loop": b[2] & 15, "speed": (b[11] + 4) & 0xFF}
        # measured: LENGTH L plays L+1 frames spread over all 16 (L = 7: 0 2 4 6 9 B D F); LOOP POS is a
        # step in that sequence; SPEED = song ticks (1/24 beat) per frame
        n = 15 - w["start"]
        w["seq"] = [0] if n == 0 else [(k * 255 // n) >> 4 for k in range(n + 1)]
        w["loopstep"] = min(n, max(0, w["loop"] - w["start"])) if play > 1 else None
        if play == 0:
            w["frame"] = b[3]
            fx += [["WAVE", f"{b[3]:02X}"], ["SPEED", "--"], ["LENGTH", "-"], ["LOOP POS", "-"]]
        else:
            w["synth"] = b[3] >> 4
            loop = f"{max(0, w['loop'] - w['start']):X}" if play > 1 else "-"
            fx += [["SYNTH", f"{b[3] >> 4:X}"], ["SPEED", f"{w['speed']:02X}"], ["LENGTH", f"{15 - w['start']:X}"],
                   ["LOOP POS", loop]]
        fx.append(["TABLE", table])
    elif t == 2:                                      # kit: two kits, samples from the ROM
        mode, vib = pitch(b[5], kit=True)
        k1, k2 = b[2] & 0x3F, b[9] & 0x3F
        name = lambda k: f" {kits[k]}" if kits and k < len(kits) else ""
        alln = lambda v: "ALL" if v == 0 else f"{v:02X}"
        fx += [["KIT", f"{k1 + 1:02X}{name(k1)}"], ["KIT 2", f"{k2 + 1:02X}{name(k2)}"],
               ["VOLUME", f"{WAVE_VOL[(b[1] >> 5) & 3]}/{OUTPUT[b[7] & 3]}"], ["PITCH", mode, ["vib"] + vib],
               ["FINETUNE", f"{b[8]:02X}"], ["OFFSET", f"{b[12]:02X}/{b[13]:02X}"],
               ["LEN", f"{alln(b[3])}/{alln(b[11])}"],
               ["LOOP", f"{'ON' if b[5] & 0x40 else 'OFF'}/{'ON' if b[5] & 0x20 else 'OFF'}"],
               ["SPEED", "0.5X" if b[2] & 0x40 else "1X"], ["CLIP", f"{b[10]:02X}"], ["TABLE", table]]
    if t < 4 and b[6] & 0x20:
        out["table"] = b[6] & 0x1F
    return out


class Song:
    def __init__(self, d, label):
        self.label = label
        steps = lambda base, n: [list(d[base + k * 16: base + k * 16 + 16]) for k in range(n)]
        bits = lambda base, n: [bool(d[base + k // 8] >> (k % 8) & 1) for k in range(n)]
        self.rows = [[d[SONG + r * 4 + c] for c in range(4)] for r in range(256)]
        self.chain_phr, self.chain_tsp = steps(CHAIN_PHR, 128), steps(CHAIN_TSP, 128)
        self.notes, self.pinstr = steps(PHRASE_NOTES, 255), steps(PHRASE_INSTR, 255)
        self.pcmd, self.pval = steps(PHRASE_CMD, 255), steps(PHRASE_VAL, 255)
        self.instr = [bytes(d[INSTR_PARAMS + i * 16: INSTR_PARAMS + i * 16 + 16]) for i in range(64)]
        self.instr_name = [d[INSTR_NAMES + i * 5: INSTR_NAMES + i * 5 + 5].split(b"\0")[0].decode("latin-1")
                           for i in range(64)]
        self.synth_params = [bytes(d[SYNTH_PARAMS + s * 16: SYNTH_PARAMS + s * 16 + 16]) for s in range(16)]
        self.wave_frames = bytes(d[WAVE_FRAMES: WAVE_FRAMES + 0x1000])
        self.version = hashlib.sha1(bytes(d)).hexdigest()[:12]
        self.chain_used, self.phrase_used = bits(CHAIN_ALLOC, 128), bits(PHRASE_ALLOC, 255)
        self.instr_used = [d[INSTR_ALLOC + i] != 0 for i in range(64)]
        self.tvol, self.ttsp = steps(TABLE_VOL, 32), steps(TABLE_TSP, 32)
        self.tc1, self.tv1 = steps(TABLE_CMD1, 32), steps(TABLE_VAL1, 32)
        self.tc2, self.tv2 = steps(TABLE_CMD2, 32), steps(TABLE_VAL2, 32)
        self.format, self.tempo = d[FORMAT_VERSION], d[TEMPO]
        self.kits = None                     # kit names, when the ROM is known (read_song)
        self._analyze()

    def itype(self, i):
        t = self.instr[i][0]
        return TYPES[t] if t < 4 else f"?{t:02X}"

    def _analyze(self):
        # where things are used: song rows -> chains -> phrases -> instruments
        self.last_row = max((r for r in range(256) if any(x != EMPTY for x in self.rows[r])), default=-1)
        self.chain_rows, self.chain_chans = defaultdict(list), defaultdict(set)
        self.chain_chan_rows = defaultdict(lambda: defaultdict(list))   # chain -> channel -> rows
        for r in range(256):
            for c, k in enumerate(self.rows[r]):
                if k != EMPTY:
                    self.chain_rows[k].append(r)
                    self.chain_chans[k].add(c)
                    self.chain_chan_rows[k][c].append(r)
        self.in_song = set(self.chain_rows)
        self.phrase_chains, self.phrase_chans = defaultdict(set), defaultdict(set)
        for c in range(128):
            if self.chain_used[c]:
                for p in self.chain_phr[c]:
                    if p != EMPTY:
                        self.phrase_chains[p].add(c)
                        self.phrase_chans[p] |= self.chain_chans.get(c, set())
        self.reachable = {p for c in self.in_song for p in self.chain_phr[c] if p != EMPTY}
        self.instr_phrases, self.instr_chans = defaultdict(set), defaultdict(set)
        for p in range(255):
            if self.phrase_used[p]:
                for i in self.pinstr[p]:
                    if i != EMPTY:
                        self.instr_phrases[i].add(p)
                        self.instr_chans[i] |= self.phrase_chans[p]

        # instruments played on another channel type (e.g. pulse on NOI): instr -> channel -> phrases
        expected = {0: {0, 1}, 1: {2}, 2: {2}, 3: {3}}
        self.off_channel = defaultdict(lambda: defaultdict(set))
        for i, ps in self.instr_phrases.items():
            t = self.instr[i][0]
            for p in ps:
                for ch in self.phrase_chans[p]:
                    if t in expected and ch not in expected[t]:
                        self.off_channel[i][ch].add(p)

        # identical instruments: same 16 setting bytes
        groups = defaultdict(list)
        for i in range(64):
            if self.instr_used[i]:
                groups[self.instr[i]].append(i)
        self.instr_dups = [g for g in groups.values() if len(g) > 1]
        self.instr_canon = {i: g[0] for g in groups.values() for i in g}

        # phrases that sound the same: same notes and commands, instruments equal or identical
        def sound_key(p):
            return tuple((self.notes[p][s],
                          self.instr_canon.get(self.pinstr[p][s], self.pinstr[p][s]),
                          self.pcmd[p][s], self.pval[p][s] if self.pcmd[p][s] else 0) for s in range(16))
        def exact_key(p):
            return tuple((self.notes[p][s], self.pinstr[p][s],
                          self.pcmd[p][s], self.pval[p][s] if self.pcmd[p][s] else 0) for s in range(16))
        empty_key = tuple((0, EMPTY, 0, 0) for _ in range(16))
        by_sound = defaultdict(list)
        for p in range(255):
            if self.phrase_used[p]:
                by_sound[sound_key(p)].append(p)
        self.empty_phrases = by_sound.pop(empty_key, [])
        self.phrase_dups = [(g, len({exact_key(p) for p in g}) == 1) for g in by_sound.values() if len(g) > 1]
        self.phrase_canon = {p: g[0] for g in by_sound.values() for p in g}
        for p in self.empty_phrases:
            self.phrase_canon[p] = self.empty_phrases[0]

        # same notes, different sound (other instrument or commands); at least 2 notes
        by_notes = defaultdict(lambda: defaultdict(list))
        for key, g in by_sound.items():
            notes = tuple(k[0] for k in key)
            if sum(1 for n in notes if n) >= 2:
                by_notes[notes][g[0]] = g
        self.same_notes = [list(v.values()) for v in by_notes.values() if len(v) > 1]

        # chains that sound the same: same (sound-equal) phrases and transposes
        by_chain = defaultdict(list)
        for c in range(128):
            if self.chain_used[c]:
                key = tuple((self.phrase_canon.get(p, p), t if p != EMPTY else 0)
                            for p, t in zip(self.chain_phr[c], self.chain_tsp[c]))
                by_chain[key].append(c)
        self.empty_chains = by_chain.pop(tuple((EMPTY, 0) for _ in range(16)), [])
        self.chain_dups = [g for g in by_chain.values() if len(g) > 1]

        # taking a slot but never heard
        self.unused_instr = [i for i in range(64) if self.instr_used[i] and not self.instr_phrases[i]]
        self.dead_instr = [i for i in range(64) if self.instr_used[i] and self.instr_phrases[i]
                           and not self.instr_phrases[i] & self.reachable]
        self.dead_chains = [c for c in range(128) if self.chain_used[c] and c not in self.in_song]
        self.no_chain = [p for p in range(255) if self.phrase_used[p] and not self.phrase_chains[p]]
        self.dead_phrases = [p for p in range(255) if self.phrase_used[p] and self.phrase_chains[p]
                             and p not in self.reachable]

        # synths: a wave instrument's synth is the upper nibble of byte 3 (checked on LSDj's screen)
        self.instr_synth = {i: self.instr[i][3] >> 4 for i in range(64)
                            if self.instr_used[i] and self.instr[i][0] == 1}
        self.synth_instr = defaultdict(list)
        for i, sy in sorted(self.instr_synth.items()):
            self.synth_instr[sy].append(i)
        self.synth_changed = [self.synth_params[sy] != DEFAULT_SYNTH for sy in range(16)]
        self.free_synths = [sy for sy in range(16) if not self.synth_instr[sy]]

        # tables: LSDj 9 keeps no usable allocation for them (0x2020 doesn't match), so a table is
        # in use when it has content or something points at it: an instrument (TABLE on) or an A command
        self.table_content = [any(self.tvol[t]) or any(self.ttsp[t]) or any(self.tc1[t]) or any(self.tc2[t])
                              for t in range(32)]
        self.instr_table = {i: self.instr[i][6] & 0x1F for i in range(64)
                            if self.instr_used[i] and self.instr[i][0] < 4 and self.instr[i][6] & 0x20}
        self.table_instr, self.table_aphr, self.table_atab = defaultdict(list), defaultdict(set), defaultdict(set)
        for i, t in sorted(self.instr_table.items()):
            self.table_instr[t].append(i)
        for p in range(255):
            if self.phrase_used[p]:
                for st in range(16):
                    if self.pcmd[p][st] == 1 and self.pval[p][st] < 32:      # A = start table
                        self.table_aphr[self.pval[p][st]].add(p)
        for t in range(32):
            for cs, vs in ((self.tc1, self.tv1), (self.tc2, self.tv2)):
                for st in range(16):
                    if cs[t][st] == 1 and vs[t][st] < 32 and vs[t][st] != t:
                        self.table_atab[vs[t][st]].add(t)
        # heard: started by a heard instrument or an A command in a played phrase, or by A from a heard table
        heard_i = {i for i in self.instr_table if self.instr_phrases[i] & self.reachable}
        heard = {self.instr_table[i] for i in heard_i} | {t for t, ps in self.table_aphr.items() if ps & self.reachable}
        used = set(self.table_instr) | set(self.table_aphr)
        for group in (heard, used):
            todo = list(group)
            while todo:
                t = todo.pop()
                for u, srcs in self.table_atab.items():
                    if t in srcs and u not in group:
                        group.add(u)
                        todo.append(u)
        self.table_heard, self.table_used = heard, used
        self.free_tables = [t for t in range(32) if not self.table_content[t] and t not in used]
        self.unused_tables = [t for t in range(32) if self.table_content[t] and t not in used]
        self.empty_table_instr = [i for i, t in sorted(self.instr_table.items()) if not self.table_content[t]]

    # ---- display helpers ----
    def table_steps(self, t):
        """16 x (VOL, TSP, CMD, CMD) as LSDj shows them; VOL with low digit F shows as 'xH'"""
        vol = lambda v: f"{v >> 4:X}H" if v & 15 == 15 else f"{v:02X}"
        return [(vol(self.tvol[t][st]), f"{self.ttsp[t][st]:02X}", cmd_str(self.tc1[t][st], self.tv1[t][st]),
                 cmd_str(self.tc2[t][st], self.tv2[t][st])) for st in range(16)]

    def instr_view(self, i):
        v = decode_instr(self.instr[i], self.kits)
        if "wave" in v and self.tempo:
            v["wave"]["frameMs"] = round(v["wave"]["speed"] * 2500 / self.tempo, 1)   # tick = 1/24 beat
        return v

    def chain_where(self, c):
        """'NOI rows 02 05-07' (per channel), or 'not in the song'"""
        cr = self.chain_chan_rows.get(c)
        if not cr:
            return "not in the song"
        return ", ".join(f"{CHANNELS[ch]} rows {ranges(rows)}" for ch, rows in sorted(cr.items()))

    def phrase_where(self, p):
        """one line per chain holding the phrase: 'chain 0A step 2 -> NOI rows 02 05-07'"""
        out = []
        for c in sorted(self.phrase_chains[p]):
            steps = ranges((st for st in range(16) if self.chain_phr[c][st] == p), 1)
            out.append(f"chain {c:02X} step {steps:<3} → {self.chain_where(c)}")
        return out or ["in no chain"]

    def phrase_channel(self, p):
        """channel a phrase is shown for: where the song plays it, else guessed from its instruments"""
        if self.phrase_chans[p]:
            return min(self.phrase_chans[p])
        for i in self.pinstr[p]:
            if i != EMPTY and self.instr[i][0] < 4:
                return (0, 2, 2, 3)[self.instr[i][0]]
        return 0

    def note_str(self, n, chan, kit):
        if n == 0:
            return "---"
        if chan == 3:                      # NOI: LSDj shows the value - 1 in hex
            return f"{n - 1:02X} "
        if kit:                            # kit sample number (LSDj shows the sample name)
            return f"k{n - 1:02X}"
        octave = (n - 1) // 12 + (2 if chan < 2 else 1)   # WAV sounds an octave lower
        return f"{NOTE_NAMES[(n - 1) % 12]}{octave:X}"

    def phrase_steps(self, p):
        """16 x (note text, instrument id or None, command text), shown as LSDj shows them"""
        chan, cur, out = self.phrase_channel(p), None, []
        for st in range(16):
            n, i, cmd, val = self.notes[p][st], self.pinstr[p][st], self.pcmd[p][st], self.pval[p][st]
            if i != EMPTY:
                cur = i
            kit = chan == 2 and cur is not None and self.instr[cur][0] == 2
            c = cmd_str(cmd, val)
            out.append((self.note_str(n, chan, kit), None if i == EMPTY else i, c))
        return out


def read_song(path):
    """Song from a .sav/.srm, or ValueError (also for a file SameBoy is still writing)"""
    try:
        data = open(path, "rb").read()
    except OSError as e:
        raise ValueError(str(e))
    label = os.path.basename(path)
    slot, name = None, None
    if len(data) == 0x20000:
        if data[0x8140] < 32:
            slot = data[0x8140]
            name = data[0x8000 + slot * 8: 0x8008 + slot * 8].split(b"\0")[0].decode("latin-1")
            label += f"  (working song, last loaded from slot {slot:02X} {name})"
    elif len(data) != 0x8000:
        raise ValueError(f"{path} is {len(data)} bytes; expected an LSDj .sav (131072) or .srm (32768)")
    d = data[:0x8000]
    for off in RB_MARKERS:
        if d[off:off + 2] != b"rb":
            raise ValueError(f"{path} has no valid LSDj working song (missing 'rb' marker at 0x{off:04X})")
    s = Song(d, label)
    s.file, s.slot = os.path.basename(path), slot
    s.title = name or os.path.splitext(s.file)[0]
    rom = os.path.splitext(path)[0] + ".gb"          # emulators keep the ROM next to its save
    if os.path.exists(rom):
        try:
            s.kits = kit_names(open(rom, "rb").read()) or None
        except OSError:
            pass
    return s


def load(path):
    try:
        return read_song(path)
    except ValueError as e:
        die(e)


# ---- commands ----
def format_warning(s):
    if s.format != KNOWN_FORMAT:
        return (f"song format {s.format:02X}: lsdj-info was verified with format {KNOWN_FORMAT:02X} "
                "(LSDj 9.3.9-9.4.2); instrument and table details may be wrong")
    return None


def cmd_report(s):
    print(bold(s.label))
    if format_warning(s):
        print(f"warning: {format_warning(s)}")
    rows = s.last_row + 1
    nch, nph, nin = sum(s.chain_used), sum(s.phrase_used), sum(s.instr_used)
    print(f"\n{bold('USAGE')}            used  free")
    print(f"  song rows        {rows:4}")
    print(f"  chains           {nch:4}  {128 - nch:4}   free: {ranges(c for c in range(128) if not s.chain_used[c])}")
    print(f"  phrases          {nph:4}  {255 - nph:4}   free: {ranges(p for p in range(255) if not s.phrase_used[p])}")
    print(f"  instruments      {nin:4}  {64 - nin:4}   free: {ranges(i for i in range(64) if not s.instr_used[i])}")
    nfs = len(s.free_synths)
    print(f"  synths           {16 - nfs:4}  {nfs:4}   free: {' '.join(f'{x:X}' for x in s.free_synths) or '-'}"
          f"   {dim('(lsdj-info FILE synths)')}")
    nft = len(s.free_tables)
    print(f"  tables           {32 - nft:4}  {nft:4}   free: {ranges(s.free_tables)}   {dim('(lsdj-info FILE tables)')}")

    print(f"\n{bold('INSTRUMENTS')}  {dim('(* = only in phrases the song never plays)')}")
    named = any(s.instr_name[i] for i in range(64) if s.instr_used[i])
    for i in range(64):
        if not s.instr_used[i]:
            continue
        ps = s.instr_phrases[i]
        chans = " ".join(CHANNELS[c] for c in sorted(s.instr_chans[i])) or "-"
        dup = f"  = {s.instr_canon[i]:02X}" if s.instr_canon[i] != i else ""
        star = "*" if ps and not ps & s.reachable else " "
        name = f"{s.instr_name[i]:<5} " if named else ""
        plist = ranges(ps) if ps else "unused"
        print(f"  {i:02X} {name}{s.itype(i):<5} {chans:<11} {len(ps):3}{star} {plist}{dup}")

    print(f"\n{bold('UNUSED')}")
    print(f"  instruments in no phrase ({len(s.unused_instr)}): {hexlist(s.unused_instr)}")
    print(f"  instruments only in phrases the song never plays ({len(s.dead_instr)}): {hexlist(s.dead_instr)}")
    print(f"  chains not in the song ({len(s.dead_chains)}): {ranges(s.dead_chains)}")
    if s.empty_chains:
        print(f"  empty chains ({len(s.empty_chains)}): {ranges(s.empty_chains)}")
    print(f"  phrases in no chain ({len(s.no_chain)}): {ranges(s.no_chain)}")
    print(f"  phrases only in chains not in the song ({len(s.dead_phrases)}): {ranges(s.dead_phrases)}")
    if s.empty_phrases:
        print(f"  empty phrases ({len(s.empty_phrases)}): {ranges(s.empty_phrases)}")
    print(f"  tables with steps that nothing starts ({len(s.unused_tables)}): {ranges(s.unused_tables)}")
    if s.empty_table_instr:
        print(f"  instruments with TABLE on, but an empty table ({len(s.empty_table_instr)}): "
              + ", ".join(f"{i:02X} → {s.instr_table[i]:02X}" for i in s.empty_table_instr))

    print(f"\n{bold('INSTRUMENTS ON ANOTHER CHANNEL TYPE')}  {dim('(e.g. a pulse instrument played on NOI)')}")
    for i in sorted(s.off_channel):
        for ch, ps in sorted(s.off_channel[i].items()):
            where = ", ".join(f"{p:02X} in chain {hexlist(c for c in s.phrase_chains[p] if ch in s.chain_chans.get(c, ()))}"
                              for p in sorted(ps))
            print(f"  {i:02X} {s.itype(i):<5} on {CHANNELS[ch]}:  phrase {where}")
    if not s.off_channel:
        print("  none")

    print(f"\n{bold('IDENTICAL INSTRUMENTS')}  {dim('(all settings equal)')}")
    for g in s.instr_dups:
        print(f"  {' = '.join(f'{i:02X}' for i in g)}   {s.itype(g[0])}"
              + ("   (all unused)" if not any(s.instr_phrases[i] for i in g) else ""))
    if not s.instr_dups:
        print("  none")

    print(f"\n{bold('PHRASES THAT SOUND THE SAME')}  {dim('(~ = only because their instruments are identical)')}")
    for g, exact in s.phrase_dups:
        print(f"  {'  ' if exact else '~ '}{' = '.join(f'{p:02X}' for p in g)}")
    if not s.phrase_dups:
        print("  none")

    print(f"\n{bold('CHAINS THAT SOUND THE SAME')}  {dim('(same phrases or sound-alike phrases, same transposes)')}")
    for g in s.chain_dups:
        print(f"  {' = '.join(f'{c:02X}' for c in g)}" + ("" if any(c in s.in_song for c in g) else "   (none in song)"))
    if not s.chain_dups:
        print("  none")

    print(f"\n{bold('SAME NOTES, DIFFERENT SOUND')}  {dim('(other instrument or commands; groups of sound-alikes)')}")
    for groups in s.same_notes:
        print("  " + "  |  ".join(" = ".join(f"{p:02X}" for p in g) for g in groups))
    if not s.same_notes:
        print("  none")


def cmd_song(s):
    print(bold(s.label))
    print(bold("\nROW  PU1 PU2 WAV NOI"))
    for r in range(s.last_row + 1):
        cells = " ".join(f"{k:02X} " if k != EMPTY else dim("-- ") for k in s.rows[r])
        print(f" {r:02X}   {cells}")


def cmd_chain(s, c):
    if not 0 <= c < 128:
        die("chain ids go from 00 to 7F")
    rows = s.chain_rows.get(c, [])
    where = (f"song rows {ranges(rows)} on {' '.join(CHANNELS[x] for x in sorted(s.chain_chans[c]))}"
             if rows else "not in the song")
    print(bold(f"CHAIN {c:02X}") + f"   {where}" + ("" if s.chain_used[c] else "   (free)"))
    print(bold("     PHR TSP"))
    for st in range(16):
        p, t = s.chain_phr[c][st], s.chain_tsp[c][st]
        print(f"  {st:X}  " + (f"{p:02X}  {t:02X}" if p != EMPTY else dim(f"--  {t:02X}")))


def cmd_phrase(s, p):
    if not 0 <= p < 255:
        die("phrase ids go from 00 to FE")
    chan = s.phrase_channel(p)
    print(bold(f"PHRASE {p:02X}") + ("" if s.phrase_used[p] else "   (free)"))
    for line in s.phrase_where(p):
        print(f"  {line}")
    if not s.phrase_chans[p]:
        print(dim(f"  never played; notes shown as on {CHANNELS[chan]}"))
    print(bold("\n     NOTE INSTR CMD"))
    for st, (note, i, c) in enumerate(s.phrase_steps(p)):
        ins = f"{i:02X}" if i is not None else "--"
        extra = dim(f"  {s.itype(i)}") if i is not None else ""
        line = f"  {st:X}  {note}  {ins}   {c}"
        print((line if (note != "---" or i is not None or c != "---") else dim(line)) + extra)


def cmd_instr(s, i):
    if not 0 <= i < 64:
        die("instrument ids go from 00 to 3F")
    name = f" {s.instr_name[i]}" if s.instr_name[i] else ""
    print(bold(f"INSTRUMENT {i:02X}{name}") + f"   {s.itype(i)}" + ("" if s.instr_used[i] else "   (free)"))
    print(f"  settings : {s.instr[i].hex(' ')}")
    for f in s.instr_view(i)["fields"]:
        icon = f[2] if len(f) > 2 else None
        extra = (f"  vibrato {('triangle', 'saw', 'square', '?')[icon[1]]}{', flipped' if icon[2] else ''}"
                 if icon and icon[0] == "vib" else "")
        print(f"    {f[0]:<9}{f[1]}{dim(extra)}")
    if i in s.instr_synth:
        sy = s.instr_synth[i]
        print(f"  synth    : {sy:X}  (waves {sy:X}0-{sy:X}F)")
    twins = [j for j in range(64) if j != i and s.instr_used[j] and s.instr[j] == s.instr[i]]
    if s.instr_used[i] and twins:
        print(f"  identical: {hexlist(twins)}")
    ps = s.instr_phrases[i]
    chains = set().union(*(s.phrase_chains[p] for p in ps)) if ps else set()
    rows = sorted({r for c in chains for r in s.chain_rows.get(c, [])})
    print(f"  channels : {' '.join(CHANNELS[c] for c in sorted(s.instr_chans[i])) or '-'}")
    print(f"  chains   : {len(chains)}  {hexlist(chains)}")
    print(f"  song rows: {len(rows)}  {ranges(rows)}")
    dead = ps - s.reachable
    print(f"  phrases  : {len(ps)}" + (f"  ({len(dead)} never played)" if dead else ""))
    for p in sorted(ps):
        for k, line in enumerate(s.phrase_where(p)):
            print(f"    {p:02X}  {line}" if k == 0 else f"        {line}")


def cmd_phrases(s):
    print(bold(s.label))
    print(bold("\n  PHRASE  CHAIN / STEP → SONG ROWS"))
    empty = set(s.empty_phrases)
    for p in range(255):
        if not s.phrase_used[p]:
            continue
        tag = dim("   (empty)") if p in empty else ""
        for k, line in enumerate(s.phrase_where(p)):
            print(f"    {p:02X}    {line}{tag}" if k == 0 else f"          {line}")


def cmd_chains(s):
    print(bold(s.label))
    print(bold("\n  CHAIN  PHRASES (step order) → SONG ROWS"))
    for c in range(128):
        if not s.chain_used[c]:
            continue
        ph = [p for p in s.chain_phr[c] if p != EMPTY]
        phs = " ".join(f"{p:02X}" for p in ph) if ph else dim("(empty)")
        print(f"    {c:02X}   {phs} → {s.chain_where(c)}")


def table_users(s, t):
    out = []
    if s.table_instr.get(t):
        out.append("instr " + hexlist(s.table_instr[t]))
    if s.table_aphr.get(t):
        out.append("A in phrase " + hexlist(s.table_aphr[t]))
    if s.table_atab.get(t):
        out.append("A in table " + hexlist(s.table_atab[t]))
    return ", ".join(out)


def cmd_table(s, t):
    if not 0 <= t < 32:
        die("table ids go from 00 to 1F")
    state = ("heard" if t in s.table_heard else "never heard" if t in s.table_used else
             "used by nothing" if s.table_content[t] else "free")
    print(bold(f"TABLE {t:02X}") + f"   {state}   {table_users(s, t)}")
    print(bold("     VOL TSP CMD CMD"))
    for st, (vol, tsp, c1, c2) in enumerate(s.table_steps(t)):
        line = f"  {st:X}  {vol}  {tsp}  {c1} {c2}"
        print(line if (vol != "00" or tsp != "00" or c1 != "---" or c2 != "---") else dim(line))


def cmd_tables(s):
    print(bold(s.label))
    print(bold("\n  TABLE  USED BY"))
    for t in range(32):
        if t in s.free_tables:
            continue
        tags = []
        if not s.table_content[t]:
            tags.append("empty")
        if t not in s.table_used:
            tags.append("used by nothing")
        elif t not in s.table_heard:
            tags.append("never heard")
        print(f"    {t:02X}   {table_users(s, t) or '-'}" + (dim("   (" + ", ".join(tags) + ")") if tags else ""))
    print(f"\n  free tables: {ranges(s.free_tables)}")
    if s.empty_table_instr:
        print(f"  instruments with TABLE on, but the table is empty: {hexlist(s.empty_table_instr)}")


def cmd_synths(s):
    print(bold(s.label))
    print(bold("\n  SYNTH  WAVES  SETTINGS  WAVE INSTRUMENTS"))
    heard = lambda i: bool(s.instr_phrases.get(i, set()) & s.reachable)
    for sy in range(16):
        ins = s.synth_instr[sy]
        txt = " ".join(f"{i:02X}" + ("" if heard(i) else "*") for i in ins) if ins else bold("free")
        print(f"    {sy:X}    {sy:X}0-{sy:X}F  {'changed' if s.synth_changed[sy] else 'default':<8}  {txt}")
    print(f"\n  free synths: {' '.join(f'{x:X}' for x in s.free_synths) or 'none'}")
    shaped = [sy for sy in s.free_synths if s.synth_changed[sy]]
    if shaped:
        print(f"  free, but settings changed (a sound shaped earlier?): {' '.join(f'{x:X}' for x in shaped)}")
    print(dim("  * = instrument never heard in the song (in no phrase, or only in phrases the song never plays)"))


def to_json(s):
    """everything the HTML viewer needs; ids are plain numbers, 255 = empty slot"""
    empty_c, empty_p = set(s.empty_chains), set(s.empty_phrases)
    chains = [{"u": s.chain_used[c], "phr": s.chain_phr[c], "tsp": s.chain_tsp[c], "empty": c in empty_c,
               "where": {str(ch): rows for ch, rows in sorted(s.chain_chan_rows.get(c, {}).items())}}
              for c in range(128)]
    phrases = []
    for p in range(255):
        steps = s.phrase_steps(p)
        phrases.append({"u": s.phrase_used[p], "notes": [x[0] for x in steps],
                        "ins": [-1 if x[1] is None else x[1] for x in steps], "cmd": [x[2] for x in steps],
                        "chains": sorted(s.phrase_chains[p]), "chans": sorted(s.phrase_chans[p]),
                        "chan": s.phrase_channel(p), "played": p in s.reachable, "empty": p in empty_p})
    instr = []
    for i in range(64):
        ps = s.instr_phrases.get(i, set())
        twins = [j for j in range(64) if j != i and s.instr_used[i] and s.instr_used[j] and s.instr[j] == s.instr[i]]
        instr.append({"u": s.instr_used[i], "type": s.itype(i), "name": s.instr_name[i],
                      "bytes": s.instr[i].hex(" ").upper(), "chans": sorted(s.instr_chans.get(i, ())),
                      "phrases": sorted(ps), "played": bool(ps & s.reachable), "twins": twins,
                      "off": sorted(s.off_channel[i]) if i in s.off_channel else [],
                      "synth": s.instr_synth.get(i), "view": s.instr_view(i) if s.instr_used[i] else None})
    synths = [{"instr": s.synth_instr[sy], "changed": s.synth_changed[sy],
               "frames": s.wave_frames[sy * 256: sy * 256 + 256].hex().upper()} for sy in range(16)]
    off = [{"i": i, "ch": ch, "phrases": [{"p": p, "chains": [c for c in sorted(s.phrase_chains[p])
                                                               if ch in s.chain_chans.get(c, ())]}
                                          for p in sorted(ps)]}
           for i in sorted(s.off_channel) for ch, ps in sorted(s.off_channel[i].items())]
    report = {"unusedInstr": s.unused_instr, "deadInstr": s.dead_instr, "deadChains": s.dead_chains,
              "emptyChains": s.empty_chains, "noChain": s.no_chain, "deadPhrases": s.dead_phrases,
              "emptyPhrases": s.empty_phrases, "instrDups": s.instr_dups,
              "phraseDups": [{"ids": g, "exact": e} for g, e in s.phrase_dups],
              "chainDups": s.chain_dups, "sameNotes": s.same_notes, "offChannel": off}
    report["freeSynths"] = s.free_synths
    report["freeTables"], report["unusedTables"] = s.free_tables, s.unused_tables
    report["emptyTableInstr"] = [{"i": i, "t": s.instr_table[i]} for i in s.empty_table_instr]
    tables = [{"steps": [list(x) for x in s.table_steps(t)], "content": s.table_content[t],
               "instr": s.table_instr.get(t, []), "aphr": sorted(s.table_aphr.get(t, ())),
               "atab": sorted(s.table_atab.get(t, ())), "used": t in s.table_used, "heard": t in s.table_heard}
              for t in range(32)]
    return {"title": s.title, "file": s.file, "slot": s.slot, "rows": s.rows[:s.last_row + 1],
            "chains": chains, "phrases": phrases, "instr": instr, "synths": synths, "tables": tables,
            "report": report, "warning": format_warning(s), "kits": bool(s.kits), "tempo": s.tempo,
            "version": s.version, "read": time.strftime("%H:%M:%S")}


def write_atomic(path, text):
    """write via a temp file + rename, so a browser never reads a half-written page"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def write_html(s, out, live):
    tpl_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "lsdj_view.html")
    tpl = open(tpl_path, encoding="utf-8").read()
    marker = "/*__DATA__*/null"
    if marker not in tpl:
        die(f"{tpl_path} has no {marker} placeholder")
    j = to_json(s)
    # live mode: the page loads <out>.live.js every 1.5 s and reloads itself when the version changes
    live_js = os.path.splitext(out)[0] + ".live.js"
    j["live"] = os.path.basename(live_js) if live else None
    data = json.dumps(j, separators=(",", ":")).replace("</", "<\\/")
    write_atomic(out, tpl.replace(marker, data, 1).replace("__TITLE__", html.escape(s.title)))
    if live:   # after the page, so a reload always finds the new page
        write_atomic(live_js, f'window.lsdjLive && lsdjLive("{s.version}");\n')


def cmd_html(s, src, out, watch=False):
    out = out or os.path.splitext(src)[0] + ".lsdj.html"
    write_html(s, out, live=watch)
    print(out)
    if not watch:
        return
    print(f"watching {src}: open the page in your browser, it reloads when the song changes (ctrl-c stops)")
    last_mtime, version = os.stat(src).st_mtime, s.version
    try:
        while True:
            time.sleep(1)
            try:
                mtime = os.stat(src).st_mtime
            except OSError:
                continue
            if mtime == last_mtime:
                continue
            try:
                s2 = read_song(src)
            except ValueError:
                continue                    # half-written by the emulator: try again next second
            last_mtime = mtime
            if s2.version == version:
                continue                    # file touched, working song unchanged
            version = s2.version
            write_html(s2, out, live=True)
            print(f"{time.strftime('%H:%M:%S')}  updated")
    except KeyboardInterrupt:
        print("\nstopped; the page stays as it is")


def main(argv):
    watch = "--watch" in argv
    argv = [a for a in argv if a != "--watch"]
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        return
    s = load(argv[1])
    what = argv[2] if len(argv) > 2 else "report"
    def hexarg():
        if len(argv) < 4:
            die(f"usage: lsdj-info FILE {what} XX")
        try:
            return int(argv[3], 16)
        except ValueError:
            die(f"'{argv[3]}' is not a hex id")
    if what == "report":
        cmd_report(s)
    elif what == "song":
        cmd_song(s)
    elif what == "chain":
        cmd_chain(s, hexarg())
    elif what == "phrase":
        cmd_phrase(s, hexarg())
    elif what in ("instr", "instrument"):
        cmd_instr(s, hexarg())
    elif what == "phrases":
        cmd_phrases(s)
    elif what == "chains":
        cmd_chains(s)
    elif what == "table":
        cmd_table(s, hexarg())
    elif what == "tables":
        cmd_tables(s)
    elif what == "synths":
        cmd_synths(s)
    elif what == "html":
        cmd_html(s, argv[1], argv[3] if len(argv) > 3 else None, watch)
    else:
        die(f"unknown command '{what}' (report, song, chain, phrase, instr, phrases, chains, synths, table, tables, html)")


if __name__ == "__main__":
    try:
        main(sys.argv)
    except BrokenPipeError:   # e.g. piped into head
        sys.exit(0)
