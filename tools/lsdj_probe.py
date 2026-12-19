#!/usr/bin/env -S python3 -I
"""lsdj_probe: show LSDj's instrument screen for chosen instrument bytes (to verify format facts).

usage:
  lsdj_probe.py run [--wav FRAMES] ROM SAV OUT SPEC ...     boot LSDj headless, one run per SPEC
  lsdj_probe.py sheet OUT sheet.png COLS NAME ...            contact sheet of runs
  lsdj_probe.py diff  OUT sheet.png BASE NAME ...            only the screen rows that differ from BASE
  lsdj_probe.py env   OUT NAME ...                           the ENV graph as one level (0-F) per column

Each run copies ROM and SAV into OUT/runs/NAME (gbshot writes the .sav back on exit: never point it
at an original), writes the 16 HEX bytes into instrument 03, makes step 0 of the phrase that the
first song row of channel CH (0-3, default 0) starts with use instrument 03, then presses
SELECT+RIGHT three times (song → chain → phrase → instrument) and takes a screenshot.

SPEC is NAME[:CH]=HEX[@KEYS][!OFFSET=HEX ...]:
  @KEYS     presses after reaching the instrument screen, comma-separated: DOWN, SELECT+RIGHT
            (a combo), WAIT30 (frames). E.g. @SELECT+RIGHT opens the instrument's table.
  !OFF=HEX  bytes written into the save copy at OFF (hex) after the instrument, e.g. !3480=0102.
--wav FRAMES records the audio of the run into OUT/runs/NAME/audio.wav, FRAMES more frames after
the last key (59.73 frames per second).

Needs gbshot (lsdj-album, tools/gbshot; path in $GBSHOT) and, for sheet/diff/env, Pillow.
Screenshots are 3x: 480 x 432. Tested with LSDj 9.4.2.
"""
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

GBSHOT = os.environ.get("GBSHOT", os.path.expanduser("~/space/64/gbdev/lsdj-album/tools/gbshot/gbshot"))
INSTR_PARAMS, SONG, CHAIN_PHR, PHRASE_INSTR = 0x3080, 0x1290, 0x2080, 0x7000
SLOT = 3
DMG = {(8, 24, 32): 2, (136, 192, 112): 1}   # gbshot's darkest and middle green, as graph levels


def run_one(rom, sav_path, out, spec, wav_frames=0):
    spec, *pokes = spec.split("!")
    name, rest = spec.split("=", 1)
    chan = 0
    if ":" in name:
        name, ch = name.split(":")
        chan = int(ch)
    hexb, _, keys = rest.partition("@")
    b = bytes.fromhex(hexb.replace(" ", "").replace("_", ""))
    if len(b) != 16:
        raise SystemExit(f"{name}: need 16 bytes, got {len(b)}")
    d = os.path.join(out, "runs", name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, "shots"))
    shutil.copyfile(rom, os.path.join(d, "t.gb"))           # a real copy, never a link
    sav = bytearray(open(sav_path, "rb").read())
    sav[INSTR_PARAMS + SLOT * 16: INSTR_PARAMS + SLOT * 16 + 16] = b
    row = next(r for r in range(256) if sav[SONG + r * 4 + chan] != 0xFF)
    phrase = sav[CHAIN_PHR + sav[SONG + row * 4 + chan] * 16]
    if phrase == 0xFF:
        raise SystemExit(f"{name}: the first chain on channel {chan} starts with an empty step")
    sav[PHRASE_INSTR + phrase * 16] = SLOT
    for poke in pokes:
        off, data = poke.split("=")
        data = bytes.fromhex(data.replace(" ", "").replace("_", ""))
        sav[int(off, 16): int(off, 16) + len(data)] = data
    open(os.path.join(d, "t.sav"), "wb").write(sav)
    presses, f = [], 190                                     # LSDj 9.4.2 is ready at frame ~190
    for k in ["DOWN"] * row + ["RIGHT"] * chan:
        presses.append(f"{k}:{f}")
        f += 20
    for _ in range(3):
        presses += [f"SELECT:{f + 8}", f"RIGHT:{f + 10}"]
        f += 50
    for k in filter(None, keys.split(",")):
        if k.startswith("WAIT"):
            f += int(k[4:])
        elif "+" in k:                                       # hold the first, press the second
            a, b = k.split("+")
            presses += [f"{a}:{f + 8}", f"{b}:{f + 10}"]
            f += 50
        else:
            presses.append(f"{k}:{f}")
            f += 20
    shot = f + 30
    extra = [f"--wav={os.path.join(d, 'audio.wav')}"] if wav_frames else []
    subprocess.run([GBSHOT, os.path.join(d, "t.gb"), os.path.join(d, "shots"), str(max(shot + 2, f + wav_frames)),
                    str(shot)] + presses + extra, capture_output=True, timeout=300)
    png = os.path.join(d, "shots", f"f{shot:05d}.png")
    return name, png if os.path.exists(png) else None


def shot(out, name):
    from PIL import Image
    d = os.path.join(out, "runs", name, "shots")
    return Image.open(os.path.join(d, sorted(os.listdir(d))[-1])).convert("RGB")


def env_levels(im):
    """LSDj's ENV graph (GB pixels x 40-103, y 48-55): dark = 2, middle green = 1 per pixel"""
    return [sum(DMG.get(im.getpixel((x * 3 + 1, y * 3 + 1)), 0) for y in range(48, 56)) for x in range(40, 104)]


def main(a):
    if len(a) < 2 or a[1] in ("-h", "--help"):
        print(__doc__.strip())
        return
    cmd = a[1]
    if cmd == "run":
        wav = 0
        if a[2] == "--wav":
            wav, a = int(a[3]), a[:2] + a[4:]
        rom, sav, out, specs = a[2], a[3], a[4], a[5:]
        with ThreadPoolExecutor(8) as ex:
            for name, png in ex.map(lambda s: run_one(rom, sav, out, s, wav), specs):
                print(f"{name:16} {png or 'FAILED'}")
        return
    from PIL import Image, ImageDraw
    if cmd == "sheet":
        out, dst, cols, names = a[2], a[3], int(a[4]), a[5:]
        ims = [shot(out, n) for n in names]
        w, h, gap = 480, 432, 6
        rows = -(-len(ims) // cols)
        sheet = Image.new("RGB", (cols * (w + gap) - gap, rows * (h + gap) - gap), (255, 0, 255))
        for i, im in enumerate(ims):
            sheet.paste(im, ((i % cols) * (w + gap), (i // cols) * (h + gap)))
        sheet.save(dst)
        print(dst)
    elif cmd == "diff":
        out, dst, base, names = a[2], a[3], a[4], a[5:]
        b, parts = shot(out, base), []
        for n in names:
            im = shot(out, n)
            rows = [r for r in range(18) if any(im.getpixel((x, r * 24 + y)) != b.getpixel((x, r * 24 + y))
                                                for x in range(0, 480, 3) for y in range(1, 24, 3))]
            parts.append((n, rows, im))
        sheet = Image.new("RGB", (590, sum(max(1, len(r)) * 24 + 6 for _, r, _ in parts)), "white")
        dr, y = ImageDraw.Draw(sheet), 0
        for n, rows, im in parts:
            dr.text((4, y + 4), n, fill="black")
            if not rows:
                dr.text((114, y + 4), "(no change)", fill="red")
                y += 30
                continue
            for r in rows:
                sheet.paste(im.crop((0, r * 24, 480, r * 24 + 24)), (110, y))
                y += 24
            y += 6
        sheet.save(dst)
        print(dst)
    elif cmd == "env":
        out, names = a[2], a[3:]
        for n in names:
            print(f"{n:16} " + "".join("0123456789ABCDEFG"[min(v, 16)] for v in env_levels(shot(out, n))))
    else:
        raise SystemExit(f"unknown command {cmd}")


if __name__ == "__main__":
    main(sys.argv)
