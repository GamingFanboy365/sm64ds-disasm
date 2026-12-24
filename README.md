# sm64ds-disasm

A disassembly of Super Mario 64 DS that you make yourself: the repository
holds tools, names, comments and documentation, and generates the assembler
source from **your own ROM**. No part of the game is in here.

The generated source is complete. For every supported release it assembles to
the original programs, which are compressed again and packed into a cartridge
image identical to the ROM you started from.

## Progress

<!-- progress:begin -->
| Version | Rebuilds identically | Files with an extractor | Functions named | Count | Main program | Overlays | ARM7 |
|---|---|---:|---|---:|---:|---:|---:|
| USA | yes | 99.9 % | `###################.` 99.9 % | 12249 of 12257 | 99.7 % | 100.0 % | 99.8 % |
| Japan | yes | 99.9 % | `###################.` 99.9 % | 12255 of 12264 | 99.7 % | 100.0 % | 99.8 % |
| USA / Australia, revision 1 | yes | 99.9 % | `###################.` 99.9 % | 12259 of 12268 | 99.7 % | 100.0 % | 99.8 % |
| Japan, revision 1 | yes | 99.9 % | `###################.` 99.9 % | 12261 of 12270 | 99.7 % | 100.0 % | 99.8 % |
| USA kiosk demo | yes | 99.9 % | `###################.` 99.9 % | 12261 of 12270 | 99.7 % | 100.0 % | 99.8 % |
| Europe | yes | 100.0 % | `###################.` 99.9 % | 12272 of 12281 | 99.7 % | 100.0 % | 99.8 % |
| China | yes | 99.9 % | `###################.` 99.9 % | 12253 of 12262 | 99.7 % | 100.0 % | 99.8 % |
| Korea | yes | 99.9 % | `###################.` 99.9 % | 10011 of 10020 | 99.7 % | 100.0 % | 99.8 % |
<!-- progress:end -->

Measured by `tools/progress.py`, never by hand. Names are written for the USA
release and carried over to the same functions of the others; functions that
only later releases have are named in `annotations/*/later/`. A function counts
as named when reading its code showed what it does, or when it is a member of a
class (known from the program's own type information) in a slot whose purpose is
known.

## Use

You need Python 3.10 or newer and GNU binutils for ARM
(`binutils-arm-none-eabi` on Debian and Ubuntu).

```
mkdir -p roms && cp /path/to/your.nds roms/us.nds
python3 tools/build.py roms/us.nds      # or --all for everything in roms/
```

The result is in `build/<release>/`: `arm9/*.s` and `arm7/*.s`, linked
`arm9.elf` and `arm7.elf` with all symbols, and `rebuilt.nds`.

## Assets

```
python3 tools/models.py roms/us.nds     # 3D models, textures, animations, previews
python3 tools/collision.py roms/us.nds  # collision maps as OBJ, JSON and pictures
python3 tools/levels.py roms/us.nds     # objects, exits, paths, cameras of every level
python3 tools/particles.py roms/us.nds  # particle effects as JSON, their textures
python3 tools/graphics2d.py roms/us.nds # tiles, screens, sprites, fonts, palettes, minimaps
python3 tools/text.py roms/us.nds       # all messages
python3 tools/sound.py roms/us.nds      # music as MIDI, samples as WAV, banks, effects
```

The files go to `build/assets/<release>/`. See `docs/` for the formats.

## Wiki

`wiki/` is a wiki about the game and its program, written from what this
project found. Most topics have a page for players and a technical one.

```
python3 tools/wiki.py roms/us.nds       # or without a ROM: no names, no pictures
```

Then open `build/wiki/html/index.html`. The same pages are in
`build/wiki/import.xml` for a MediaWiki. Pictures and object tables need the
files of the extractors above. How to write pages is in
[wiki/README.md](wiki/README.md).

## Findings

- [The releases compared](docs/releases.md)
- [Left over in the ROM](docs/unused.md): stage select, crash screen, test
  levels, objects nobody creates
- [Tried in the running game](docs/tested.md)
- [Slips in the program](docs/bugs.md)

## License

CC0 1.0, see `LICENSE`. It covers what is in this repository. The game belongs
to its owners, and nothing generated from a ROM should be published.
