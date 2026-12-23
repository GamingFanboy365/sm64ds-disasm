"""Find code, functions, literals and data in the programs of one release.

A release is a list of modules. The ARM9 side has the static program ("main"),
the blocks it copies to tightly coupled memory at start-up ("itcm", "dtcm")
and the overlays ("ov000" ...), many of which share address ranges. The ARM7
side has its own program and the block it copies to its private memory.

The analysis follows the code from the entry points, then closes the gaps
that remain inside the text section of each module.
"""

import bisect
import re
import struct

import arm

MOV_LR_PC = 0xE1A0E00F      # makes the following jump a call

UNKNOWN, ARM, THUMB, LITERAL = 0, 1, 2, 3


class Module:
    def __init__(self, name, base, data, v5=True, bss=0, seeds=(),
                 text_limit=None, thumb_pointers=False):
        self.name, self.base, self.data, self.v5 = name, base, bytes(data), v5
        self.end = base + len(data)
        self.bss_end = self.end + bss
        self.map = bytearray(len(data) // 2 + 1)    # one entry per halfword
        self.starts = {}            # function address -> is thumb
        self.edges = []             # (from, to) of branches inside the module
        self.calls = {}             # address of call -> (target, thumb)
        self.loads = {}             # address of load -> address of literal
        self.literals = {}          # address of literal -> size
        self.tables = {}            # address of a jump table's first word -> n
        self.seeds = list(seeds)
        self.constructors = []      # static constructors, in order
        self.text_end = self.fill_from = base
        self.text_limit = text_limit or self.end
        self.thumb_pointers = thumb_pointers
        self.queue = []
        self.made = set()           # starts that split() came up with

    def __contains__(self, addr):
        return self.base <= addr < self.end

    def word(self, addr):
        return struct.unpack_from("<I", self.data, addr - self.base)[0]

    def half(self, addr):
        return struct.unpack_from("<H", self.data, addr - self.base)[0]

    def kind(self, addr):
        return self.map[(addr - self.base) >> 1]

    # -- following code ---------------------------------------------------

    def decode(self, addr, thumb):
        if thumb:
            if addr + 2 > self.end:
                return None
            nxt = self.half(addr + 2) if addr + 4 <= self.end else None
            return arm.decode_thumb(self.half(addr), nxt, addr, self.v5)
        if addr + 4 > self.end or addr & 3:
            return None
        return arm.decode_arm(self.word(addr), addr, self.v5)

    def walk(self, start, thumb, strict=False):
        """Follow code from start. Returns the marks to make, or None if the
        bytes do not hold up as code."""
        seen, lits, edges, calls, loads = {}, {}, [], {}, {}
        todo, mark = [start], THUMB if thumb else ARM
        while todo:
            pc = todo.pop()
            while pc not in seen:
                if not self.base <= pc < self.end:
                    return None
                have = self.map[(pc - self.base) >> 1]
                if have:
                    if have == mark:
                        break       # joins code that is already known
                    return None
                ins = self.decode(pc, thumb)
                if ins is None:
                    return None
                text, flow, ref, size = ins
                if strict and _odd(text, flow, pc == start):
                    return None
                seen[pc] = size
                if flow == arm.LOAD:
                    if not ref in self or ref & 3:
                        return None
                    lits[ref] = 4
                    loads[pc] = ref
                elif flow in (arm.CALL, arm.CALLX):
                    calls[pc] = ref, thumb != (flow == arm.CALLX)
                elif flow in (arm.JUMP, arm.BRANCH):
                    if ref in self:
                        edges.append((pc, ref))
                        todo.append(ref)
                    elif flow == arm.JUMP:
                        calls[pc] = ref, thumb
                    else:
                        calls[pc] = ref, thumb
                elif not thumb and text.startswith("add") and " pc, pc, " in text:
                    # Jump table made of branches, bounds check in front.
                    count = self.table_size(pc, text)
                    if count:
                        for i in range(count + 1):
                            todo.append(pc + 4 + 4 * i)
                        lits.setdefault(-pc, count)
                if flow in (arm.JUMP, arm.END) and not (
                        flow == arm.END and not thumb and pc - 4 in seen
                        and self.word(pc - 4) == MOV_LR_PC):
                    break
                pc += size
        if strict:
            for addr in lits:
                if addr > 0 and addr in seen:
                    return None
        return seen, lits, edges, calls, loads

    def table_size(self, pc, text):
        """Entries of the branch table behind `add<cond> pc, pc, rN, lsl #2`.

        The bounds check in front has one of these forms:
            cmp rN, #max                                    addls pc, ...
            cmp rN, #max;  bgt ..;  cmp rN, #0              addge pc, ...
            cmp rM, #max;  bgt ..;  subs rN, rM, #min       addpl pc, ...
        """
        word = self.word(pc)
        cond, reg, low, start = word >> 28, word & 15, 0, 4
        if cond in (0xA, 0x5):
            for back in range(4, 20, 4):
                if pc - back < self.base:
                    return 0
                word = self.word(pc - back)
                if cond == 0xA and word & 0x0FFF0FFF == 0x03500000 | reg << 16:
                    break
                if cond == 0x5 and word & 0x0FF0F000 == 0x02500000 | reg << 12:
                    low, reg = _immediate(word), word >> 16 & 15
                    break
            else:
                return 0
            start = back + 4
        for back in range(start, 32 + start, 4):
            if pc - back < self.base:
                break
            word = self.word(pc - back)
            if word & 0x0FF00000 != 0x03500000:
                continue
            if cond not in (0xA, 0x5):
                return _immediate(word) + 1
            if word >> 16 & 15 == reg:
                count = _immediate(word) - low + 1
                # Not a proven bound, so the entries must look the part.
                good = 0
                while good < count and pc + 12 + 4 * good <= self.end \
                        and self.word(pc + 8 + 4 * good) >> 24 == 0xEA:
                    good += 1
                return good
        return 0

    def commit(self, start, thumb, result):
        seen, lits, edges, calls, loads = result
        mark = THUMB if thumb else ARM
        for pc, size in seen.items():
            at = (pc - self.base) >> 1
            for i in range(size >> 1):
                self.map[at + i] = mark
        for addr, size in lits.items():
            if addr < 0:
                self.tables[-addr + 8] = size
                continue
            at = (addr - self.base) >> 1
            if self.map[at] == UNKNOWN:
                self.map[at] = self.map[at + 1] = LITERAL
                self.literals[addr] = size
        self.edges += edges
        self.calls.update(calls)
        self.loads.update(loads)

    def add(self, addr, thumb, strict=False):
        """Register addr as a function. Returns True when that worked."""
        if addr in self.starts:
            return True
        if addr not in self or addr & (1 if thumb else 3):
            return False
        have = self.kind(addr)
        if have == (THUMB if thumb else ARM):
            self.starts[addr] = thumb
            return True
        if have:
            return False
        result = self.walk(addr, thumb, strict)
        if result is None:
            return False
        self.starts[addr] = thumb
        self.commit(addr, thumb, result)
        self.queue += result[3].values()
        return True

    def plausible(self, addr, thumb):
        """Could a function start at addr?"""
        if addr in self.starts:
            return True
        if addr not in self or self.kind(addr) != UNKNOWN \
                or addr & (1 if thumb else 3):
            return False
        return self.walk(addr, thumb, True) is not None

    # -- structure --------------------------------------------------------

    def extend(self, addr, thumb, strict=False):
        """Mark code that belongs to the function around it."""
        result = self.walk(addr, thumb, strict)
        if result is None:
            return False
        self.commit(addr, thumb, result)
        self.queue += result[3].values()
        return True

    def split(self):
        """A branch over the head of another function must be a tail call."""
        changed = True
        while changed:
            changed = False
            order = sorted(self.starts)
            for src, dst in self.edges:
                if dst in self.starts:
                    continue
                own = bisect.bisect_right(order, src) - 1
                other = bisect.bisect_right(order, dst) - 1
                if own != other:
                    self.starts[dst] = self.kind(dst) == THUMB
                    self.made.add(dst)
                    changed = True
                    break

    def join(self, called):
        """Drop starts that only a number in some data pointed to, by chance:
        no function has a branch into the middle of the next one, or simply
        goes on into it."""
        for addr in sorted(set(self.starts) - called):
            order = sorted(self.starts)
            at = order.index(addr)
            if not at:
                continue
            first = order[at - 1]
            last = order[at + 1] if at + 1 < len(order) else self.end
            if any(first <= src < addr < dst < last or first < dst < addr <= src < last
                   for src, dst in self.edges) or self.goes_on(addr):
                del self.starts[addr]

    def goes_on(self, addr):
        """Does the instruction before addr lead to it? A call may not."""
        if self.starts[addr] or self.kind(addr - 4) != ARM:
            return False
        ins = self.decode(addr - 4, False)
        return ins is not None and ins[1] in (arm.NEXT, arm.LOAD, arm.BRANCH)

    def crossed(self, addr):
        """Is there a branch from before addr to a place behind it?"""
        for src, dst in self.edges:
            if src < addr < dst or dst <= addr < src:
                if not any(src < s <= addr for s in self.starts):
                    return True
        return False

    def grow(self):
        """Continue behind the last known function while the bytes keep
        looking like functions."""
        limit = min(self.end, self.text_limit)
        addr = self.text_end
        while addr < limit and self.kind(addr) == UNKNOWN and self.add(addr, False, True):
            while addr < limit and self.kind(addr) != UNKNOWN:
                addr += 2
        self.text_end = max(self.text_end, addr)

    def fill(self, strict_from):
        """Turn gaps in the text section into functions."""
        found, addr = 0, self.fill_from
        limit = self.end - self.base >> 1
        while True:
            at = self.map.find(b"\0", (addr - self.base) >> 1)
            if at < 0 or at >= limit:
                break
            addr = self.base + at * 2
            if addr >= strict_from:
                break
            if addr & 3:
                addr += 2
                continue
            before = self.map[at - 1] if at else UNKNOWN
            if before == ARM and self.crossed(addr) and self.extend(addr, False):
                found += 1
                continue
            if before == THUMB and self.crossed(addr) and self.extend(addr, True):
                found += 1
                continue
            order = (True, False) if before == THUMB or before == LITERAL \
                and self.after_thumb(at) else (False,)
            for thumb in order:
                if before in (ARM, THUMB) and not _entry(self, addr, thumb) \
                        and self.extend(addr, thumb, True):
                    found += 1          # unreachable tail of a function
                    break
                if self.add(addr, thumb, True):
                    found += 1
                    break
            else:
                addr += 4
                continue
        return found

    def after_thumb(self, at):
        """Is the code in front of the literals before map[at] Thumb?"""
        while at and self.map[at - 1] in (LITERAL, UNKNOWN):
            at -= 1
        return at > 0 and self.map[at - 1] == THUMB

    def last_code(self):
        """End of the last function that something refers to."""
        at = max(self.map.rfind(bytes((k,))) for k in (ARM, THUMB, LITERAL))
        return self.base + (at + 1) * 2


def _immediate(word):
    """The constant in a data processing instruction."""
    value, turn = word & 0xFF, (word >> 8 & 15) * 2
    return (value >> turn | value << 32 - turn) & 0xFFFFFFFF


CONDS = ("eq", "ne", "hs", "lo", "mi", "pl", "vs", "vc", "hi", "ls", "ge", "lt",
         "gt", "le")
RARE = ("rsc", "teq", "cmn", "swp", "strt", "ldrt", "strbt", "ldrbt",
        "stmda", "ldmda", "ldmib", "qd", "qa", "qs")
FLAGGED = {base + "s" for base in arm.DP + arm.SHIFT + ("mul", "mla", "rrx")}


def _odd(text, flow, first):
    """Things compilers do not generate; used to reject data as code."""
    name = text.split(" ", 1)[0]
    conditional = name[-2:] in CONDS and name not in FLAGGED \
        and name not in ("teq", "svc", "bics")
    if conditional and (first or name[-2:] in ("vs", "vc")):
        return True
    if first and name.startswith(RARE):
        return True
    return name.startswith("rsc")


SAVED = re.compile(r"\b(r[4-9]|r10|fp)\b")


def _entry(module, addr, thumb):
    """Does the code at addr look like the start of a function? It does not
    when it uses registers a caller keeps to itself, or takes the stack down
    before it has put anything there."""
    for _ in range(12):
        ins = module.decode(addr, thumb)
        if ins is None:
            return False
        text, flow, _, size = ins
        name, _, args = text.partition(" ")
        if name.startswith(("push", "stm")):
            return True
        if name.startswith("pop") or text.startswith("add sp, sp") \
                or name.startswith("ldm") and re.match(r"sp!.*\b(lr|pc)\b", args):
            return False
        if not name.startswith(("str", "cmp", "cmn", "tst", "teq")):
            args = args.partition(",")[2]
        if SAVED.search(args):
            return False
        if flow in (arm.JUMP, arm.END):
            return True
        addr += size
    return True


class Release:
    """All modules of one processor in one release."""

    def __init__(self, modules):
        self.modules = modules
        self.fixed = [m for m in modules if not m.name.startswith("ov")]
        self.overlays = [m for m in modules if m.name.startswith("ov")]
        self.links = {}             # module name -> overlays it works with
        self.skips = set()          # (module, overlay, address): this address
                                    # is not meant for that linked overlay

    def owner(self, addr, frm=None):
        """The module an address belongs to, as seen from module frm."""
        if frm is not None and frm.base <= addr < frm.bss_end:
            return frm
        for module in self.fixed:
            if module.base <= addr < module.bss_end:
                return module
        if frm is not None:
            for module in self.links.get(frm.name, ()):
                if module.base <= addr < module.bss_end \
                        and (frm.name, module.name, addr) not in self.skips:
                    return module
        return None

    def link(self, pending):
        """Decide which of the overlays sharing an address range a module
        works with: the one where its calls consistently hit functions. The
        main program works with several; a call that would end up in the middle
        of a function of one overlay belongs to another."""
        wanted = {}
        for module, target, thumb in pending:
            wanted.setdefault(module.name, {})[target] = thumb
        byname = {m.name: m for m in self.modules}
        changed = False
        for name, targets in wanted.items():
            module = byname[name]
            have = self.links.setdefault(name, [])
            left = {t: th for t, th in targets.items()
                    if not any(t in m and (name, m.name, t) not in self.skips
                               for m in have)}
            while left:
                best = None
                for other in self.overlays:
                    if other in have or module.name != "main" and \
                            other.base < module.bss_end and module.base < other.bss_end:
                        continue
                    if any(other.base < h.bss_end and h.base < other.bss_end
                           for h in have) and module.name != "main":
                        continue
                    inside = [t for t in left if t in other]
                    good = [t for t in inside if other.plausible(t, left[t])
                            and _entry(other, t, left[t])]
                    if good and len(good) >= 0.9 * len(inside):
                        score = len(good), sum(t in other.starts for t in good)
                        if best is None or score > best[0]:
                            best = score, other, inside, good
                        elif score == best[0]:
                            best = score, None, inside, good    # a draw
                if best is None or best[1] is None:
                    break
                have.append(best[1])
                changed = True
                for target in best[2]:
                    if target in best[3] or name != "main":
                        del left[target]
                    else:
                        self.skips.add((name, best[1].name, target))
        return changed

    def candidates(self, addr):
        return [m for m in self.overlays if addr in m]

    def run(self):
        for module in self.modules:
            for addr, thumb in module.seeds:
                module.add(addr, thumb)
        pending = []
        for _ in range(20):
            before = sum(len(m.starts) for m in self.modules), \
                sum(m.map.count(b"\0") for m in self.modules)
            pending = self.settle(pending)
            for module in self.modules:
                module.split()
                self.pointers(module)
                module.split()
            pending = self.settle(pending)
            for module in self.modules:
                module.fill(max(module.last_code(), module.text_end))
                module.text_end = max(module.text_end, module.last_code())
            pending = self.settle(pending)
            linked = self.link(pending)
            if linked:
                for module, target, thumb in pending:
                    module.queue.append((target, thumb))
                pending = self.settle([])
            for module in self.modules:
                module.grow()
            if not linked and before == (sum(len(m.starts) for m in self.modules),
                          sum(m.map.count(b"\0") for m in self.modules)):
                break
        self.prune()
        self.pending = pending

    def prune(self):
        """Drop function starts nothing refers to and that do not look like
        one either: tails that were reached before their function was."""
        called = {(m.name, a) for m in self.modules for a, _ in m.seeds}
        for module in self.modules:
            for target, _ in module.calls.values():
                owner = self.owner(target, module)
                if owner is not None:
                    called.add((owner.name, target))
        for module in self.modules:
            for addr in module.made:
                if (module.name, addr) not in called:
                    module.starts.pop(addr, None)
            for addr, thumb in list(module.starts.items()):
                before = module.map[((addr - module.base) >> 1) - 1]
                if (module.name, addr) not in called and before in (ARM, THUMB) \
                        and not _entry(module, addr, thumb):
                    del module.starts[addr]
            module.join({a for name, a in called if name == module.name})
            module.split()

    def settle(self, pending):
        """Process call targets until none are left. Calls into address
        ranges shared by several overlays stay in the returned list."""
        work = True
        while work:
            work = False
            for module in self.modules:
                queue, module.queue = module.queue, []
                for target, thumb in queue:
                    owner = self.owner(target, module)
                    if owner is None:
                        if self.candidates(target):
                            pending.append((module, target, thumb))
                    if owner is not None and target in owner:
                        work |= target not in owner.starts
                        owner.add(target, thumb)
        return pending

    def pointers(self, module):
        """Words that point at something that can only be a function."""
        def try_word(value):
            thumb = bool(value & 1)
            if thumb and not module.thumb_pointers:
                return
            target = value & ~1
            owner = self.owner(target, module)
            if owner is None or target not in owner or target in owner.starts:
                return
            if target >= max(owner.text_end, owner.last_known):
                return
            if owner.kind(target) == UNKNOWN and not target & (1 if thumb else 3) \
                    and _entry(owner, target, thumb):
                owner.add(target, thumb, True)

        for m in self.modules:
            m.last_known = m.last_code()
        for addr in list(module.literals):
            try_word(module.word(addr))
        data = module.data
        words = struct.unpack("<%dI" % (len(data) // 4), data[:len(data) & ~3])
        kinds = module.map
        for i, value in enumerate(words):
            if kinds[i * 2] == UNKNOWN and 0x01FF8000 <= value < 0x03900000:
                try_word(value)
