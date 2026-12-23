#!/usr/bin/env python3
"""Look things up in a release while reading its code.

    python3 tools/xref.py ROM show MODULE:ADDRESS     one function, disassembled
    python3 tools/xref.py ROM to MODULE:ADDRESS       who calls or loads it
    python3 tools/xref.py ROM from MODULE:ADDRESS     what it calls and loads
    python3 tools/xref.py ROM strings [TEXT]          strings and their users
    python3 tools/xref.py ROM data MODULE:ADDRESS [N] N words as they are

Names from annotations/ are used where they exist. The analysis is cached in
build/cache.
"""

import argparse
import os
import pickle
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import annotations  # noqa: E402
import disasm       # noqa: E402
import match        # noqa: E402
import ndsrom       # noqa: E402
import program      # noqa: E402
import registers    # noqa: E402
import releases     # noqa: E402

CACHE = os.path.join(annotations.ROOT, "build", "cache")


class View:
    def __init__(self, path, side):
        with open(path, "rb") as f:
            image = f.read()
        self.release_name = releases.identify(image)
        cache = os.path.join(CACHE, "%s-%s-%d.pickle" % (
            self.release_name, side, os.path.getmtime(program.__file__.replace(
                "program", "analyze"))))
        if self.release_name and os.path.exists(cache):
            with open(cache, "rb") as f:
                self.release = pickle.load(f)
        else:
            rom = ndsrom.Rom(image)
            self.release = (program.analyze_arm9 if side == "arm9"
                            else program.analyze_arm7)(rom)
            if self.release_name:
                os.makedirs(CACHE, exist_ok=True)
                temporary = "%s.%d" % (cache, os.getpid())
                with open(temporary, "wb") as f:
                    pickle.dump(self.release, f)
                os.replace(temporary, cache)
        names, notes = annotations.all_names(
            self.release_name, side, self.release)
        self.writer = disasm.Writer(self.release, disasm.Names(names), notes,
                                    registers.ARM9 if side == "arm9" else registers.ARM7)
        self.modules = {m.name: m for m in self.release.modules}
        self.functions = match.functions(self.release)

    def parse(self, text):
        """MODULE:ADDRESS, a bare address of a fixed module, or a name."""
        if ":" in text:
            module, addr = text.split(":")
            return self.modules[module], int(addr, 16)
        for (module, addr), name in self.writer.names.given.items():
            if name == text:
                return self.modules[module], addr
        found = re.match(r"(?:\w+_)?(ov\d{3})_([0-9a-f]{8})$", text)
        if found:
            return self.modules[found.group(1)], int(found.group(2), 16)
        addr = int(text.rsplit("_", 1)[-1], 16)
        owner = self.release.owner(addr)
        if owner is None:
            sys.exit("%s is in no fixed module, write MODULE:ADDRESS" % text)
        return owner, addr

    def name(self, m, addr):
        if addr in m and self.writer.labels[m.name].get(addr):
            return self.writer.symbol(m, addr)
        return self.writer.names.get(m, addr, "data" if addr in m else "bss")

    def function_at(self, m, addr):
        for f in self.functions[m.name]:
            if f.start <= addr < f.end:
                return f
        return None

    def show(self, m, addr):
        f = self.function_at(m, addr)
        if f is None:
            sys.exit("no function there")
        lines, at = [], f.start
        labels = self.writer.labels[m.name]
        stops = sorted(a for a in labels if f.start < a < f.end) + [f.end]
        while at < f.end:
            kind = m.kind(at)
            if labels.get(at):
                self.writer.head(m, at, labels[at], kind, lines)
            if kind in (1, 2):
                before = at
                at += self.writer.instruction(m, at, kind == 2, lines)
                lines[-1] = "%08x%s" % (before, lines[-1])
            else:
                at = self.writer.data(m, at, next(s for s in stops if s > at), lines)
        print("\n".join(lines))

    def users(self, m, addr):
        """Yields (function or None, place, how)."""
        for functions in self.functions.values():
            for f in functions:
                for at, target in f.calls:
                    if target == addr and self.release.owner(target, f.module) is m:
                        yield f, "calls"
                for at, value in f.refs:
                    if value & ~1 == addr & ~1 and \
                            self.release.owner(value & ~1, f.module) is m:
                        yield f, "loads"
        for other in self.release.modules:
            for at, value in self.writer.words(other):
                if value & ~1 == addr & ~1 and other.kind(at) == 0 and \
                        self.release.owner(value & ~1, other) is m:
                    yield (other, at), "data"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=
                                     argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rom")
    parser.add_argument("action", choices=("show", "to", "from", "strings", "data"))
    parser.add_argument("what", nargs="*")
    parser.add_argument("--side", choices=("arm9", "arm7"), default="arm9")
    args = parser.parse_args()
    view = View(args.rom, args.side)
    if args.action == "strings":
        for m in view.release.modules:
            for addr, kind in sorted(view.writer.labels[m.name].items()):
                if kind == "data" and view.writer.is_text(m, addr):
                    text = disasm.TEXT.match(m.data, addr - m.base).group()[:-1].decode()
                    if not args.what or args.what[0].lower() in text.lower():
                        who = sorted({view.name(f.module, f.start) for f, how
                                      in view.users(m, addr) if how != "data"}) \
                            if args.what else []
                        print("%s:%08x %r %s" % (m.name, addr, text, " ".join(who)))
        return
    if args.action == "data":
        m, addr = view.parse(args.what[0])
        for i in range(int(args.what[1], 0) if len(args.what) > 1 else 16):
            at = addr + 4 * i
            if at + 4 > m.end:
                break
            value = m.word(at)
            print("%s:%08x  %08x  %s" % (m.name, at, value,
                                         view.writer.target(m, value, False) or ""))
        return
    for what in args.what:
        m, addr = view.parse(what)
        if args.action == "show":
            view.show(m, addr)
        elif args.action == "to":
            for who, how in view.users(m, addr):
                if how == "data":
                    print("data   %s:%08x" % (who[0].name, who[1]))
                else:
                    print("%s  %s:%08x %s" % (how, who.module.name, who.start,
                                              view.name(who.module, who.start)))
        else:
            f = view.function_at(m, addr)
            for how, pairs in (("calls", f.calls), ("loads", f.refs)):
                for at, target in pairs:
                    owner = view.release.owner(target & ~1, m)
                    print("%s  +%x %s" % (how, at * 4, view.name(owner, target)
                                          if owner else "%08x" % target))


if __name__ == "__main__":
    main()
