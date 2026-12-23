"""Write the modules of an analysed program as GNU assembler source."""

import os
import re

import arm
from analyze import ARM, LITERAL, THUMB, UNKNOWN

CHUNK = 0x10000         # start a new file at the first function behind this
TEXT = re.compile(rb"[\x20-\x7e\n\r\t]{4,}\0")


class Names:
    """Symbol names: annotated ones, or ones made from kind and address."""

    def __init__(self, given=None):
        self.given = given or {}        # (module name, address) -> name

    def get(self, module, addr, kind):
        name = self.given.get((module.name, addr))
        if name:
            return name
        if module.name.startswith("ov"):
            return "%s_%s_%08x" % (kind, module.name, addr)
        return "%s_%08x" % (kind, addr)


class Writer:
    def __init__(self, release, names, comments=None, registers=None):
        self.release, self.names = release, names
        self.comments = comments or {}  # (module, address) -> list of lines
        self.registers = registers or {}
        self.absolute = {}              # symbols the linker script defines
        self.labels = {m.name: {} for m in release.modules}
        self.collect()

    # -- symbols ----------------------------------------------------------

    def collect(self):
        """Find every address inside a module that needs a label."""
        for m in self.release.modules:
            labels = self.labels[m.name]
            for addr in m.starts:
                labels[addr] = "func"
        for m in self.release.modules:
            for src, dst in m.edges:
                self.labels[m.name].setdefault(dst, "loc")
            for addr in m.literals:
                self.labels[m.name].setdefault(addr, "lit")
        for m in self.release.modules:
            for addr, value in self.words(m):
                self.target(m, value, addr in m.literals)
        for m in self.release.modules:
            for name, addr in self.names.given:
                if name == m.name and addr in m:
                    if self.labels[name].get(addr) in (None, "lit"):
                        self.labels[name][addr] = "data"

    def words(self, m):
        """All words that may hold an address: literals and plain data."""
        kinds = m.map
        for addr in range(m.base, m.end - 3, 4):
            kind = kinds[(addr - m.base) >> 1]
            if kind == LITERAL or kind == UNKNOWN and not kinds[(addr - m.base >> 1) + 1]:
                yield addr, m.word(addr)

    def target(self, m, value, literal):
        """Symbolic form of a word, or None when it is just a number.
        Registers the label on the way."""
        if value in self.registers and literal:
            name = self.registers[value]
            self.absolute[name] = value
            return name
        owner = self.release.owner(value & ~1, m)
        if owner is None:
            return None
        addr = value & ~1
        if owner is m and m.fill_from > m.base and value < m.base + 0x100:
            return None                     # small offsets from the base
        if addr not in owner:
            if value & 3 and not literal:
                return None
            name = self.names.get(owner, value, "bss")
            self.absolute[name] = value
            return name
        labels = self.labels[owner.name]
        kind = owner.kind(addr)
        if kind == THUMB:
            if value & 1 and labels.get(addr) == "func":
                return self.symbol(owner, addr)
            return None
        if value & 1 and kind == ARM:
            return None
        if kind == ARM:
            if labels.get(addr) in ("func", "loc", "xloc"):
                if labels[addr] == "loc":
                    labels[addr] = "xloc"
                return self.symbol(owner, addr)
            return None
        # Data. Odd addresses are only believable when a string starts there.
        if value & 3 and not (literal or self.is_text(owner, value)):
            return None
        if kind == LITERAL and value not in labels:
            return None
        if labels.get(value) in (None, "lit"):
            labels[value] = "data" if kind == UNKNOWN else "xlit"
        return self.symbol(owner, value)

    def is_text(self, m, addr):
        at = addr - m.base
        return (at == 0 or m.data[at - 1] == 0) and TEXT.match(m.data, at) is not None

    def symbol(self, m, addr):
        kind = self.labels[m.name][addr]
        return self.names.get(m, addr, {"func": "func", "data": "data"}.get(kind, "lab"))

    def label(self, m, addr):
        """Name used by instructions that refer to addr."""
        kind = self.labels[m.name].get(addr)
        if kind in ("loc", "lit"):
            return ".L_%08x" % addr
        if kind is None:
            return None
        return self.symbol(m, addr)

    def call_name(self, m, addr, thumb):
        owner = self.release.owner(addr, m)
        if owner is not None and addr in owner and self.labels[owner.name].get(addr):
            if self.labels[owner.name][addr] == "loc":
                self.labels[owner.name][addr] = "xloc"
            return self.symbol(owner, addr)
        name = "ext_%08x" % addr
        self.absolute[name] = addr | (1 if thumb else 0)
        return name

    # -- output -----------------------------------------------------------

    def write(self, folder):
        """Write all modules; returns {module name: [files]}."""
        os.makedirs(folder, exist_ok=True)
        for m in self.release.modules:      # settle labels used by calls
            for target, thumb in m.calls.values():
                self.call_name(m, target, thumb)
        return {m.name: self.write_module(m, folder) for m in self.release.modules}

    def write_module(self, m, folder):
        files, lines = [], None
        section = '.section .%s, "ax", %%progbits' % m.name
        limit, addr = m.base, m.base
        state = None
        labels = self.labels[m.name]
        stops = sorted(a for a in labels if m.base <= a < m.end)
        stops.append(m.end)
        next_stop = 0

        def flush():
            if lines:
                path = os.path.join(folder, "%s_%08x.s" % (m.name, first))
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n")
                files.append(path)

        while addr < m.end:
            if addr >= limit and (labels.get(addr) in ("func", "data") or lines is None):
                flush()
                first, limit, state = addr, addr + CHUNK, None
                lines = ["\t.syntax unified", "\t" + section, ""]
            while stops[next_stop] <= addr and next_stop < len(stops) - 1:
                next_stop += 1
            kind = m.kind(addr)
            if labels.get(addr):
                self.head(m, addr, labels[addr], kind, lines)
            if kind in (ARM, THUMB):
                if state != kind:
                    if labels.get(addr) != "func":
                        lines.append("\t.arm" if kind == ARM else "\t.thumb")
                    state = kind
                addr += self.instruction(m, addr, kind == THUMB, lines)
                continue
            addr = self.data(m, addr, stops[next_stop], lines)
        flush()
        return files

    def head(self, m, addr, label, kind, lines):
        notes = self.comments.get((m.name, addr), ())
        if label == "func":
            name = self.symbol(m, addr)
            lines.append("")
            lines += ["@ " + note if note else "@" for note in notes]
            if kind == THUMB:
                lines += ["\t.thumb", "\t.global " + name, "\t.thumb_func", name + ":"]
            else:
                lines += ["\t.arm", "\t.global " + name,
                          "\t.type %s, %%function" % name, name + ":"]
        elif label in ("loc", "lit"):
            lines.append(".L_%08x:" % addr)
        else:
            name = self.symbol(m, addr)
            if label == "data":
                lines.append("")
            lines += ["@ " + note if note else "@" for note in notes]
            lines += ["\t.global " + name, name + ":"]

    def instruction(self, m, addr, thumb, lines):
        text, flow, ref, size = m.decode(addr, thumb)
        note = ""
        if ref is not None:
            if flow == arm.LOAD:
                name = self.label(m, ref) or ".+%d" % (ref - addr)
                if ref in m:
                    value = self.target(m, m.word(ref), True)
                    note = "\t@ =%s" % (value or "%#x" % m.word(ref))
            elif addr in m.calls:
                name = self.call_name(m, *m.calls[addr])
            else:
                name = self.label(m, ref)
            text = text.format(name)
        extra = self.comments.get((m.name, addr, "inline"))
        if extra:
            note = "\t@ " + extra
        op, _, rest = text.partition(" ")
        lines.append("\t%s\t%s%s" % (op, rest, note) if rest else "\t" + op)
        return size

    def data(self, m, addr, stop, lines):
        """Write data from addr up to the next label or code."""
        kinds = m.map
        end = addr
        while end < stop and kinds[(end - m.base) >> 1] in (UNKNOWN, LITERAL):
            end += 2 - (end & 1)
        end = min(end, stop)
        raw = m.data
        while addr < end:
            at = addr - m.base
            if self.is_text(m, addr):
                match = TEXT.match(raw, at)
                if addr + len(match.group()) <= end:
                    lines.append('\t.asciz\t"%s"' % quote(match.group()[:-1]))
                    addr += len(match.group())
                    pad = -addr & 3
                    if pad and addr + pad <= end and not any(raw[addr - m.base:addr - m.base + pad]):
                        lines.append("\t.space\t%d" % pad)
                        addr += pad
                    continue
            if addr & 3 or end - addr < 4:
                size = min(4 - (addr & 3), end - addr)
                lines.append("\t.byte\t" + ", ".join(
                    "0x%02x" % b for b in raw[at:at + size]))
                addr += size
                continue
            zeros = at
            while zeros < end - m.base and raw[zeros] == 0:
                zeros += 1
            run = (zeros - at) & ~3
            if run >= 16:
                lines.append("\t.space\t%#x" % run)
                addr += run
                continue
            row = []
            while addr + 4 <= end and len(row) < 4:
                if row and self.is_text(m, addr):
                    break
                value = m.word(addr)
                name = self.target(m, value, addr in m.literals)
                if name:
                    if row:
                        break
                    row = [name]
                    addr += 4
                    break
                row.append("0x%08x" % value)
                addr += 4
            lines.append("\t.word\t" + ", ".join(row))
        return addr


def quote(raw):
    out = []
    for byte in raw:
        ch = chr(byte)
        if ch in '"\\':
            out.append("\\" + ch)
        elif 32 <= byte < 127:
            out.append(ch)
        else:
            out.append("\\%03o" % byte)
    return "".join(out)
