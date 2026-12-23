# Working on this repository

This is a CC0 "bring your own ROM" disassembly. The repository holds only
original work: tools, annotations, build files, docs and tests.

- Never commit anything taken from a ROM: no binaries, hex dumps, copied
  tables, text, graphics, models, sound or level data. A short fact (an
  address, an instruction under discussion, a hash, a file name) is fine.
- Tools write to `build/` only. `build/` and ROM files are git-ignored.
- Everything stated in the repository must be checkable against the code it
  describes. Leave out what has not been verified; an address-based name is
  better than a wrong name.
- Do not copy code, names or text from other projects or websites.
- Tools are plain Python 3 (standard library only) plus GNU binutils for
  `arm-none-eabi`. Tests must run without a ROM.
- Before every push: `python3 -m unittest discover tests`, and, with ROMs at
  hand, `python3 tools/build.py --all`. Do not push on failure.
- Numbers about progress come from `tools/progress.py`, never by hand.
