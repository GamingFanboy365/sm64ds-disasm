"""ARM (v4T / v5TE) and Thumb instruction decoder.

decode_arm(word, addr, v5) and decode_thumb(half, next_half, addr, v5) return

    (text, flow, ref, size)

or None when the bits are not an instruction that GNU as would write back in
exactly the same way.

text   GNU unified syntax. When the instruction refers to an address the text
       contains one "{}" where the operand goes.
flow   NEXT    falls through to the next instruction
       BRANCH  may go to ref, may fall through
       JUMP    always goes to ref
       CALL    calls ref (CALLX: and switches between ARM and Thumb)
       END     leaves through a register; never falls through
       ICALL   calls through a register, falls through
ref    target address, or address of the literal for a pc-relative load
"""

NEXT, BRANCH, JUMP, CALL, CALLX, END, ICALL, LOAD = range(8)

REG = ("r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7",
       "r8", "sb", "sl", "fp", "ip", "sp", "lr", "pc")
REG = tuple("r9" if r == "sb" else "r10" if r == "sl" else r for r in REG)
COND = ("eq", "ne", "hs", "lo", "mi", "pl", "vs", "vc",
        "hi", "ls", "ge", "lt", "gt", "le", "", None)
DP = ("and", "eor", "sub", "rsb", "add", "adc", "sbc", "rsc",
      "tst", "teq", "cmp", "cmn", "orr", "mov", "bic", "mvn")
SHIFT = ("lsl", "lsr", "asr", "ror")


def reglist(mask):
    out, i = [], 0
    while i < 16:
        if mask >> i & 1:
            j = i
            while j + 1 < 13 and mask >> (j + 1) & 1 and i < 13:
                j += 1
            if j - i >= 2:
                out.append(REG[i] + "-" + REG[j])
            else:
                out += [REG[k] for k in range(i, j + 1)]
            i = j
        i += 1
    return "{" + ", ".join(out) + "}"


def rotated(field):
    """Value of a 12-bit rotated immediate, or None if as would encode the
    same value differently."""
    rot, imm = (field >> 8) * 2, field & 0xFF
    value = (imm >> rot | imm << (32 - rot)) & 0xFFFFFFFF if rot else imm
    for r in range(0, 32, 2):       # as takes the smallest rotation that fits
        v = (value << r | value >> (32 - r)) & 0xFFFFFFFF if r else value
        if v < 256:
            return value if r == rot else None
    return None


def shifted(word):
    """Register operand with optional shift (low 12 bits)."""
    rm = REG[word & 15]
    kind = SHIFT[word >> 5 & 3]
    if word & 0x10:
        if word & 0x80:
            return None
        return "%s, %s %s" % (rm, kind, REG[word >> 8 & 15])
    amount = word >> 7 & 31
    if not amount:
        if kind == "lsl":
            return rm
        if kind == "ror":
            return rm + ", rrx"
        amount = 32
    return "%s, %s #%d" % (rm, kind, amount)


def num(value):
    return "#%d" % value if -10 < value < 10 else (
        "#%#x" % value if value >= 0 else "#-%#x" % -value)


_memo = {}


def decode_arm(word, addr, v5=True):
    """See the module text."""
    key = word, v5
    if key in _memo:
        result = _memo[key]
        if result is None or result[2] is None:
            return result
    else:
        try:
            result = _arm(word, v5)
        except TypeError:           # a helper said None: not canonical
            result = None
        _memo[key] = result
        if result is None or result[2] is None:
            return result
    text, flow, rel, size = result
    return text, flow, addr + 8 + rel & 0xFFFFFFFF, size


def _arm(w, v5):
    cond = w >> 28
    c = COND[cond]
    if cond == 15:
        if not v5:
            return None
        if w >> 25 == 0x7D:
            off = ((w & 0xFFFFFF) ^ 0x800000) - 0x800000
            return "blx {}", CALLX, off * 4 + (w >> 23 & 2), 4
        if w & 0x0D70F000 == 0x0550F000:
            if w >> 25 & 1:
                if w & 0x10:
                    return None
                op = ("" if w >> 23 & 1 else "-") + shifted(w & 0xFFF)
                return "pld [%s, %s]" % (REG[w >> 16 & 15], op), NEXT, None, 4
            off = w & 0xFFF
            if not off:
                if not w >> 23 & 1:
                    return None
                return "pld [%s]" % REG[w >> 16 & 15], NEXT, None, 4
            return "pld [%s, %s]" % (REG[w >> 16 & 15],
                                     num(off if w >> 23 & 1 else -off)), NEXT, None, 4
        return None
    top = w >> 25 & 7
    rn, rd = w >> 16 & 15, w >> 12 & 15
    if top == 5:
        off = (((w & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4
        if w >> 24 & 1:
            return "bl%s {}" % c, CALL, off, 4
        return "b%s {}" % c, JUMP if cond == 14 else BRANCH, off, 4
    if top in (0, 1):
        op, s = w >> 21 & 15, w >> 20 & 1
        if top == 0 and w & 0x90 == 0x90:
            return _arm_extra(w, c, v5)
        if 8 <= op <= 11 and not s:
            return _arm_misc(w, c, cond, v5)
        if top == 1:
            value = rotated(w & 0xFFF)
            if rn == 15 and value > 0xFFFF:
                return None
            src = "#%d" % value if value < 10 else "#%#x" % value
        else:
            src = shifted(w)
            if src is None:
                return None
        name = DP[op]
        if 8 <= op <= 11:
            if rd:
                return None
            return "%s%s %s, %s" % (name, c, REG[rn], src), NEXT, None, 4
        flow = NEXT
        if rd == 15:
            flow = END if cond == 14 else NEXT
        s = "s" if s else ""
        if op in (13, 15):
            if rn:
                return None
            if op == 13 and top == 0 and w & 0xFF0:
                # A shift: unified syntax spells it as its own mnemonic.
                rm = REG[w & 15]
                kind = SHIFT[w >> 5 & 3]
                if w & 0x10:
                    amount = REG[w >> 8 & 15]
                else:
                    amount = w >> 7 & 31
                    if not amount and kind == "ror":
                        return "rrx%s%s %s, %s" % (s, c, REG[rd], rm), flow, None, 4
                    amount = "#%d" % (amount or 32)
                return "%s%s%s %s, %s, %s" % (kind, s, c, REG[rd], rm, amount), flow, None, 4
            return "%s%s%s %s, %s" % (name, s, c, REG[rd], src), flow, None, 4
        return "%s%s%s %s, %s, %s" % (name, s, c, REG[rd], REG[rn], src), flow, None, 4
    if top in (2, 3):
        load, byte = w >> 20 & 1, w >> 22 & 1
        pre, up, wb = w >> 24 & 1, w >> 23 & 1, w >> 21 & 1
        name = ("ldr" if load else "str") + ("b" if byte else "")
        if not pre and wb:
            name += "t"
        if rd == 15 and (byte or wb and not pre):
            return None
        if (wb or not pre) and (rn == 15 or (rn == rd)):
            return None
        if top == 2:
            off = w & 0xFFF
            if rn == 15 and pre and not wb and load and not byte and rd != 15:
                return "ldr%s %s, {}" % (c, REG[rd]), LOAD, off if up else -off, 4
            if not off and not up:
                return None
            arg = num(off if up else -off) if off else ""
            if rn == 15 and rd == 15 and off & 3:
                return None
            if not off and (wb or not pre):
                arg = "#0"
        else:
            if w & 0x10 or w & 15 == 15:
                return None
            arg = ("" if up else "-") + shifted(w & 0xFFF)
        if pre:
            mem = "[%s%s]%s" % (REG[rn], ", " + arg if arg else "", "!" if wb else "")
        else:
            mem = "[%s], %s" % (REG[rn], arg)
        flow = END if load and rd == 15 and cond == 14 else NEXT
        return "%s%s %s, %s" % (name, c, REG[rd], mem), flow, None, 4
    if top == 4:
        regs, load = w & 0xFFFF, w >> 20 & 1
        if not regs or rn == 15:
            return None
        wb = w >> 21 & 1
        if wb and regs >> rn & 1:
            # Base in the list with write-back: only a store of the lowest
            # register, or a load of the user mode registers.
            if regs & ((1 << rn) - 1) if not load else \
                    not w >> 22 & 1 or regs >> 15:
                return None
        mode = ("da", "ia", "db", "ib")[w >> 23 & 3]
        caret = "^" if w >> 22 & 1 else ""
        flow = END if load and regs >> 15 & 1 and cond == 14 else NEXT
        if rn == 13 and wb and not caret and regs & (regs - 1):
            if load and mode == "ia":
                return "pop%s %s" % (c, reglist(regs)), flow, None, 4
            if not load and mode == "db":
                return "push%s %s" % (c, reglist(regs)), flow, None, 4
        return "%s%s%s %s%s, %s%s" % ("ldm" if load else "stm", mode, c, REG[rn],
                                      "!" if wb else "", reglist(regs), caret), flow, None, 4
    if top == 7:
        if w >> 24 & 1:
            return "svc%s #%#x" % (c, w & 0xFFFFFF), NEXT, None, 4
        if w >> 4 & 1 and w >> 8 & 15 == 15:
            load = w >> 20 & 1
            if rd == 15 and not load:
                return None
            return "%s%s p15, %d, %s, c%d, c%d, %d" % (
                "mrc" if load else "mcr", c, w >> 21 & 7,
                "APSR_nzcv" if rd == 15 else REG[rd], rn, w & 15, w >> 5 & 7), NEXT, None, 4
    return None


def _arm_extra(w, c, v5):
    """Multiplies, swaps, halfword and doubleword transfers."""
    rn, rd, rs, rm = w >> 16 & 15, w >> 12 & 15, w >> 8 & 15, w & 15
    kind = w >> 5 & 3
    if kind == 0:
        op = w >> 20 & 0xFF
        if op < 4:
            s = "s" if op & 1 else ""
            if 15 in (rn, rs, rm):
                return None
            if op & 2:
                if rd == 15:
                    return None
                return "mla%s%s %s, %s, %s, %s" % (s, c, REG[rn], REG[rm], REG[rs], REG[rd]), NEXT, None, 4
            if rd:
                return None
            return "mul%s%s %s, %s, %s" % (s, c, REG[rn], REG[rm], REG[rs]), NEXT, None, 4
        if 8 <= op < 16:
            if 15 in (rn, rd, rs, rm) or rn == rd:
                return None
            return "%s%s%s %s, %s, %s, %s" % (("umull", "umlal", "smull", "smlal")[op >> 1 & 3],
                                              "s" if op & 1 else "", c, REG[rd], REG[rn],
                                              REG[rm], REG[rs]), NEXT, None, 4
        if op in (0x10, 0x14) and not rs:
            if 15 in (rn, rd, rm) or rn in (rd, rm):
                return None
            return "swp%s%s %s, %s, [%s]" % ("b" if op == 0x14 else "", c, REG[rd], REG[rm], REG[rn]), NEXT, None, 4
        return None
    pre, up, imm, wb, load = (w >> n & 1 for n in (24, 23, 22, 21, 20))
    if load:
        name = ("", "ldrh", "ldrsb", "ldrsh")[kind]
    else:
        name = ("", "strh", "ldrd", "strd")[kind]
        if kind > 1 and (not v5 or rd & 1 or rd == 14):
            return None
    if rd == 15 or not pre and wb or (wb or not pre) and (rn == 15 or rn == rd):
        return None
    if imm:
        off = rs << 4 | rm
        if not off and not up or rn == 15:
            return None
        arg = num(off if up else -off) if off else "#0" if wb or not pre else ""
    else:
        if rs or rm == 15:
            return None
        arg = ("" if up else "-") + REG[rm]
    if pre:
        mem = "[%s%s]%s" % (REG[rn], ", " + arg if arg else "", "!" if wb else "")
    else:
        mem = "[%s], %s" % (REG[rn], arg)
    return "%s%s %s, %s" % (name, c, REG[rd], mem), NEXT, None, 4


def _arm_misc(w, c, cond, v5):
    """The opcodes hidden behind tst/teq/cmp/cmn without the S bit."""
    rn, rd, rs, rm = w >> 16 & 15, w >> 12 & 15, w >> 8 & 15, w & 15
    op = w >> 21 & 3
    if w >> 25 & 1:
        if op & 1 and rd == 15 and rn:
            return "msr%s %s_%s, #%#x" % (c, "SPSR" if op & 2 else "CPSR", _fields(rn),
                                         rotated(w & 0xFFF)), NEXT, None, 4
        return None
    low = w >> 4 & 15
    if low == 0:
        if op & 1:
            if rd != 15 or rs or not rn:
                return None
            return "msr%s %s_%s, %s" % (c, "SPSR" if op & 2 else "CPSR", _fields(rn), REG[rm]), NEXT, None, 4
        if rn != 15 or w & 0xFFF or rd == 15:
            return None
        return "mrs%s %s, %s" % (c, REG[rd], "SPSR" if op & 2 else "CPSR"), NEXT, None, 4
    if low == 1 and op == 1 and w >> 8 & 0xFFF == 0xFFF:
        return "bx%s %s" % (c, REG[rm]), END if cond == 14 else NEXT, None, 4
    if not v5:
        return None
    if low == 1 and op == 3 and rn == 15 and rs == 15 and 15 not in (rd, rm):
        return "clz%s %s, %s" % (c, REG[rd], REG[rm]), NEXT, None, 4
    if low == 3 and op == 1 and w >> 8 & 0xFFF == 0xFFF:
        return "blx%s %s" % (c, REG[rm]), ICALL, None, 4
    if low == 5 and not rs:
        if 15 in (rn, rd, rm):
            return None
        return "%s%s %s, %s, %s" % (("qadd", "qsub", "qdadd", "qdsub")[op], c, REG[rd], REG[rm], REG[rn]), NEXT, None, 4
    if low & 9 == 8:
        if 15 in (rn, rd, rs, rm):
            return None
        x, y = "bt"[w >> 5 & 1], "bt"[w >> 6 & 1]
        if op == 0:
            return "smla%s%s%s %s, %s, %s, %s" % (x, y, c, REG[rn], REG[rm], REG[rs], REG[rd]), NEXT, None, 4
        if op == 1:
            if x == "b":
                return "smlaw%s%s %s, %s, %s, %s" % (y, c, REG[rn], REG[rm], REG[rs], REG[rd]), NEXT, None, 4
            if rd:
                return None
            return "smulw%s%s %s, %s, %s" % (y, c, REG[rn], REG[rm], REG[rs]), NEXT, None, 4
        if op == 2:
            return "smlal%s%s%s %s, %s, %s, %s" % (x, y, c, REG[rd], REG[rn], REG[rm], REG[rs]), NEXT, None, 4
        if rd:
            return None
        return "smul%s%s%s %s, %s, %s" % (x, y, c, REG[rn], REG[rm], REG[rs]), NEXT, None, 4
    return None


def _fields(mask):
    return "".join(ch for bit, ch in ((8, "f"), (4, "s"), (2, "x"), (1, "c")) if mask & bit)


ALU = ("ands", "eors", "lsls", "lsrs", "asrs", "adcs", "sbcs", "rors",
       "tst", "rsbs", "cmp", "cmn", "orrs", "muls", "bics", "mvns")


def decode_thumb(h, h2, addr, v5=True):
    """Decode one Thumb instruction; h2 is the halfword behind it (or None)."""
    r = REG
    top = h >> 13
    if top == 0:
        op = h >> 11 & 3
        rd, rs = h & 7, h >> 3 & 7
        if op < 3:
            amount = h >> 6 & 31
            if op == 0 and not amount:
                return "movs %s, %s" % (r[rd], r[rs]), NEXT, None, 2
            return "%s %s, %s, #%d" % (("lsls", "lsrs", "asrs")[op], r[rd], r[rs],
                                       amount or 32), NEXT, None, 2
        name = "subs" if h >> 9 & 1 else "adds"
        arg = h >> 6 & 7
        if h >> 10 & 1:
            if rd == rs:
                return None         # as prefers the 8-bit form
            return "%s %s, %s, #%d" % (name, r[rd], r[rs], arg), NEXT, None, 2
        return "%s %s, %s, %s" % (name, r[rd], r[rs], r[arg]), NEXT, None, 2
    if top == 1:
        name = ("movs", "cmp", "adds", "subs")[h >> 11 & 3]
        return "%s %s, #%#x" % (name, r[h >> 8 & 7], h & 0xFF), NEXT, None, 2
    if top == 2:
        if h >> 10 == 0x10:
            op, rm, rd = h >> 6 & 15, r[h >> 3 & 7], r[h & 7]
            if op == 9:
                return "rsbs %s, %s, #0" % (rd, rm), NEXT, None, 2
            if op == 13:
                return "muls %s, %s, %s" % (rd, rm, rd), NEXT, None, 2
            return "%s %s, %s" % (ALU[op], rd, rm), NEXT, None, 2
        if h >> 10 == 0x11:
            op, rm, rd = h >> 8 & 3, h >> 3 & 15, h & 7 | h >> 4 & 8
            if op == 3:
                if h & 7:
                    return None
                if h & 0x80:
                    if not v5 or rm == 15:
                        return None
                    return "blx %s" % r[rm], ICALL, None, 2
                return "bx %s" % r[rm], END, None, 2
            if op == 1:
                if rd < 8 and rm < 8 or 15 in (rd, rm):
                    return None
                return "cmp %s, %s" % (r[rd], r[rm]), NEXT, None, 2
            flow = END if rd == 15 else NEXT
            if op == 2 and rd < 8 and rm < 8:
                return None
            if op == 0:
                if rd < 8 and rm < 8:
                    return None
                return "add %s, %s" % (r[rd], r[rm]), flow, None, 2
            return "mov %s, %s" % (r[rd], r[rm]), flow, None, 2
        if h >> 11 == 9:
            return "ldr %s, {}" % r[h >> 8 & 7], LOAD, (addr + 4 & ~3) + (h & 0xFF) * 4, 2
        name = ("str", "strh", "strb", "ldrsb", "ldr", "ldrh", "ldrb", "ldrsh")[h >> 9 & 7]
        return "%s %s, [%s, %s]" % (name, r[h & 7], r[h >> 3 & 7], r[h >> 6 & 7]), NEXT, None, 2
    if top == 3 or h >> 12 == 8:
        off, rn, rd = h >> 6 & 31, r[h >> 3 & 7], r[h & 7]
        if h >> 12 == 8:
            name, off = ("ldrh" if h >> 11 & 1 else "strh"), off * 2
        else:
            name = ("str", "ldr", "strb", "ldrb")[h >> 11 & 3]
            if h >> 12 == 6:
                off *= 4
        return "%s %s, [%s%s]" % (name, rd, rn, ", " + num(off) if off else ""), NEXT, None, 2
    if h >> 12 == 9:
        off = (h & 0xFF) * 4
        return "%s %s, [sp%s]" % ("ldr" if h >> 11 & 1 else "str", r[h >> 8 & 7],
                                  ", " + num(off) if off else ""), NEXT, None, 2
    if h >> 12 == 10:
        return "add %s, %s, #%#x" % (r[h >> 8 & 7], "sp" if h >> 11 & 1 else "pc",
                                     (h & 0xFF) * 4), NEXT, None, 2
    if h >> 12 == 11:
        if h >> 8 == 0xB0:
            return "%s sp, #%#x" % ("sub" if h & 0x80 else "add", (h & 0x7F) * 4), NEXT, None, 2
        if h >> 9 & 3 == 2:
            load, extra, regs = h >> 11 & 1, h >> 8 & 1, h & 0xFF
            if not (regs or extra):
                return None
            regs |= extra << (15 if load else 14)
            return "%s %s" % ("pop" if load else "push", reglist(regs)), \
                END if load and extra else NEXT, None, 2
        if h >> 8 == 0xBE and v5:
            return "bkpt #%#x" % (h & 0xFF), NEXT, None, 2
        return None
    if h >> 12 == 12:
        regs, rn = h & 0xFF, h >> 8 & 7
        if not regs:
            return None
        if h >> 11 & 1:
            return "ldmia %s%s, %s" % (r[rn], "" if regs >> rn & 1 else "!", reglist(regs)), NEXT, None, 2
        if regs >> rn & 1 and regs & ((1 << rn) - 1):
            return None
        return "stmia %s!, %s" % (r[rn], reglist(regs)), NEXT, None, 2
    if h >> 12 == 13:
        cond = h >> 8 & 15
        if cond == 15:
            return "svc #%#x" % (h & 0xFF), NEXT, None, 2
        if cond == 14:
            return None
        off = ((h & 0xFF) ^ 0x80) - 0x80
        return "b%s {}" % COND[cond], BRANCH, addr + 4 + off * 2, 2
    if h >> 11 == 0x1C:
        off = ((h & 0x7FF) ^ 0x400) - 0x400
        return "b {}", JUMP, addr + 4 + off * 2, 2
    if h >> 11 == 0x1E and h2 is not None:
        off = (((h & 0x7FF) ^ 0x400) - 0x400) << 12
        if h2 >> 11 == 0x1F:
            return "bl {}", CALL, addr + 4 + off + (h2 & 0x7FF) * 2 & 0xFFFFFFFF, 4
        if h2 >> 11 == 0x1D and v5 and not h2 & 1:
            return "blx {}", CALLX, (addr + 4 + off + (h2 & 0x7FF) * 2) & 0xFFFFFFFC, 4
    return None
