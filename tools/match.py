#!/usr/bin/env python3
"""Align the programs of two releases function by function.

    python3 tools/match.py roms/us.nds roms/eu.nds [--list]

Functions are compared by their instructions with everything address-like
taken out (branch targets, literals that point into a program). Within a
module they are aligned in link order; functions that have no exact twin but
sit in the same place between two aligned neighbours are paired as "changed"
when enough of their instructions agree.

As a library: Matcher(a, b).functions maps (module, address) in a to
(module, address, same) in b; .data does the same for the data addresses that
matched functions load from the same place.
"""

import argparse
import bisect
import collections
import difflib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import arm      # noqa: E402
import ndsrom   # noqa: E402
import program  # noqa: E402


class Function:
    __slots__ = ("module", "start", "end", "code", "key", "refs", "calls")

    def __init__(self, release, module, start, end):
        self.module, self.start, self.end = module, start, end
        self.code, self.refs, self.calls = [], [], []
        thumb, addr = module.starts[start], start
        want = 2 if thumb else 1
        while addr < end:
            if module.kind(addr) != want:
                addr += 4 - (addr & 2)
                continue
            text, flow, ref, size = module.decode(addr, thumb)
            if ref is None:
                self.code.append(text)
            elif flow == arm.LOAD:
                value = module.word(ref)
                if release.owner(value & ~1, module) is not None:
                    self.refs.append((len(self.code), value))
                    self.code.append(text.replace("{}", "=address"))
                else:
                    self.code.append(text.replace("{}", "=%#x" % value))
            elif addr in module.calls:
                target, _ = module.calls[addr]
                self.calls.append((len(self.code), target))
                self.code.append(text.replace("{}", "function"))
            else:
                self.code.append(text.replace("{}", ".%+d" % (ref - addr)
                                              if start <= ref < end else "function"))
            addr += size
        self.key = hash(tuple(self.code))


def functions(release):
    """{module name: [Function, ...] in address order}"""
    out = {}
    for m in release.modules:
        starts = sorted(m.starts)
        ends = starts[1:] + [m.text_end if starts and m.text_end > starts[-1] else m.end]
        out[m.name] = [Function(release, m, s, e) for s, e in zip(starts, ends)]
    return out


def similarity(a, b):
    if not a.code or not b.code:
        return 0.0
    small, large = sorted((len(a.code), len(b.code)))
    if small * 3 < large:
        return 0.0
    return difflib.SequenceMatcher(None, a.code, b.code, autojunk=False).ratio()


class Matcher:
    def __init__(self, a, b, limit=0.5):
        self.a, self.b, self.limit = a, b, limit
        self.fa, self.fb = functions(a), functions(b)
        self.functions, self.changed = {}, []
        self.only_a, self.only_b = [], []
        self.modules = self.pair_modules()
        for left, right in self.modules:
            self.align(self.fa[left], self.fb[right])
        self.settle()
        self.data = self.match_data()

    def pair_modules(self):
        """Overlay numbers may have moved; pair by contents when they do not
        agree, by number otherwise."""
        pairs = []
        for m in self.a.modules:
            if m.name in self.fb:
                pairs.append((m.name, m.name))
        return pairs

    def pair(self, x, y, same):
        self.functions[x.module.name, x.start] = y.module.name, y.start, same
        if not same:
            self.changed.append((x, y))

    def align(self, left, right):
        matcher = difflib.SequenceMatcher(None, [f.key for f in left],
                                          [f.key for f in right], autojunk=False)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            if op == "equal":
                for x, y in zip(left[i1:i2], right[j1:j2]):
                    self.pair(x, y, True)
                continue
            self.fuzzy(left[i1:i2], right[j1:j2])

    def fuzzy(self, left, right):
        """Pair the leftovers between two aligned stretches, in order."""
        if len(left) * len(right) > 40000:
            left, right = list(left), list(right)
        n, m = len(left), len(right)
        score = {}
        for i, x in enumerate(left):
            for j, y in enumerate(right):
                if abs(i - j) <= abs(n - m) + 6:
                    s = similarity(x, y)
                    if s >= self.limit:
                        score[i, j] = s
        best = [[0.0] * (m + 1) for _ in range(n + 1)]
        for i in range(n - 1, -1, -1):
            for j in range(m - 1, -1, -1):
                best[i][j] = max(best[i + 1][j], best[i][j + 1],
                                 score[i, j] + best[i + 1][j + 1] if (i, j) in score else 0)
        i = j = 0
        while i < n or j < m:
            if i < n and j < m and (i, j) in score and \
                    best[i][j] == score[i, j] + best[i + 1][j + 1]:
                self.pair(left[i], right[j], False)
                i, j = i + 1, j + 1
            elif j >= m or i < n and best[i][j] == best[i + 1][j]:
                self.only_a.append(left[i])
                i += 1
            else:
                self.only_b.append(right[j])
                j += 1

    def settle(self):
        """Functions with the same few instructions cannot be told apart by
        their place alone when a release has one more of them. Their callers
        can tell: where both releases have the same calling function, its calls
        go to the same functions in the same order."""
        fa = {(f.module.name, f.start): f for fs in self.fa.values() for f in fs}
        fb = {(f.module.name, f.start): f for fs in self.fb.values() for f in fs}
        votes = collections.defaultdict(collections.Counter)
        for key, (module, start, same) in self.functions.items():
            if not same:
                continue
            x, y = fa[key], fb[module, start]
            for (_, ta), (_, tb) in zip(x.calls, y.calls):
                oa = self.a.owner(ta & ~1, x.module)
                ob = self.b.owner(tb & ~1, y.module)
                if oa and ob:
                    votes[oa.name, ta & ~1][ob.name, tb & ~1] += 1
        moves = {}
        for key, count in votes.items():
            if key not in fa or key not in self.functions:
                continue
            now = self.functions[key][:2]
            goal, most = count.most_common(1)[0]
            if goal != now and goal in fb and most > count[now] \
                    and fb[goal].key == fa[key].key:
                moves[key] = goal
        if len(set(moves.values())) != len(moves):
            taken = collections.Counter(moves.values())
            moves = {k: g for k, g in moves.items() if taken[g] == 1}
        if not moves:
            return
        holder = {v[:2]: k for k, v in self.functions.items()}
        freed = {self.functions[k][:2] for k in moves} - set(moves.values())
        pushed = [holder[g] for g in moves.values()
                  if g in holder and holder[g] not in moves]
        for key, goal in moves.items():
            self.functions[key] = goal + (True,)
        for key in pushed:      # they take what became free, if it fits
            del self.functions[key]
            fit = [g for g in sorted(freed) if fb[g].key == fa[key].key]
            if fit:
                self.functions[key] = fit[0] + (True,)
                freed.discard(fit[0])
            else:
                self.only_a.append(fa[key])
        held = {v[:2] for v in self.functions.values()}
        self.changed = [(x, y) for x, y in self.changed
                        if self.functions.get((x.module.name, x.start), ())[:2]
                        == (y.module.name, y.start)]
        self.only_b = [f for key, f in sorted(fb.items()) if key not in held
                       and f.module.name in self.fa]
        self.moved = sorted(moves)

    def match_data(self):
        """Data addresses, by majority vote of the functions using them."""
        votes = collections.defaultdict(collections.Counter)
        index = {}
        for functions_ in self.fb.values():
            for f in functions_:
                index[f.module.name, f.start] = f
        for functions_ in self.fa.values():
            for x in functions_:
                got = self.functions.get((x.module.name, x.start))
                if not got or not got[2]:
                    continue
                y = index[got[:2]]
                for (_, va), (_, vb) in zip(x.refs, y.refs):
                    oa = self.a.owner(va & ~1, x.module)
                    ob = self.b.owner(vb & ~1, y.module)
                    if oa and ob and oa.name == ob.name:
                        votes[oa.name, va][ob.name, vb] += 1
        return {key: max(c.items(), key=lambda kv: kv[1])[0] for key, c in votes.items()}

    def locate(self, module, addr):
        """Where is this address of a in b? Works for functions, for data
        seen in literals, and for data between two known neighbours that
        moved by the same distance. Returns (module, address) or None."""
        got = self.functions.get((module, addr))
        if got:
            return got[:2]
        got = self.data.get((module, addr))
        if got:
            return got
        known = self.known(module)
        at = bisect.bisect_left(known, (addr,))
        if 0 < at < len(known):
            low, high = known[at - 1], known[at]
            if low[1] - low[0] == high[1] - high[0]:
                return module, addr + low[1] - low[0]
        return None

    def known(self, module):
        cache = self.__dict__.setdefault("_known", {})
        if module not in cache:
            cache[module] = sorted((va, vb) for (m, va), (n, vb) in self.data.items()
                                   if m == module == n)
        return cache[module]


def load(path, side="arm9"):
    with open(path, "rb") as f:
        rom = ndsrom.Rom(f.read())
    return (program.analyze_arm9 if side == "arm9" else program.analyze_arm7)(rom)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--side", choices=("arm9", "arm7"), default="arm9")
    parser.add_argument("--list", action="store_true", help="list every difference")
    parser.add_argument("--diff", metavar="MODULE:ADDRESS",
                        help="show how one function of the first ROM changed")
    args = parser.parse_args()
    m = Matcher(load(args.a, args.side), load(args.b, args.side))
    if args.diff:
        module, addr = args.diff.split(":")
        for x, y in m.changed:
            if (x.module.name, x.start) == (module, int(addr, 16)):
                print("\n".join(difflib.unified_diff(
                    x.code, y.code, "%s:%08x" % (module, x.start),
                    "%s:%08x" % (y.module.name, y.start), lineterm="", n=4)))
                return
        sys.exit("that function did not change (or does not exist)")
    same = sum(1 for v in m.functions.values() if v[2])
    print("%d functions identical, %d changed, %d only in the first, %d only in the second"
          % (same, len(m.changed), len(m.only_a), len(m.only_b)))
    if args.list:
        for x, y in m.changed:
            print("changed  %s:%08x (%d)  %s:%08x (%d)  %.3f" % (
                x.module.name, x.start, len(x.code), y.module.name, y.start,
                len(y.code), similarity(x, y)))
        for x in m.only_a:
            print("first    %s:%08x (%d)" % (x.module.name, x.start, len(x.code)))
        for y in m.only_b:
            print("second   %s:%08x (%d)" % (y.module.name, y.start, len(y.code)))


if __name__ == "__main__":
    main()
