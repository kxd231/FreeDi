#!/usr/bin/env python3
"""Polish texts for FreeDi's Q1 Pro screen firmware.

Replaces the Russian texts of q1_pro_stable_v2.09.tft with the Polish ones from
pl_strings.json, so selecting "Polski" (Russian's place in the language list) shows
the screen in Polish. Standard library only.

The file is a compiled TJC (Nextion) project. Only the user code is touched: a chain
of blocks, each a little-endian u32 length followed by one statement. A language
switch is a chain of branches

    09 00 04 05 <u32 var> ,<lang>,1, 03 <u32 skip>   if (var == lang), else skip bytes
    01 <u32 attr> ="text"                            attr = "text"
    T  03 <u32 offset>                               jump to the end of the chain

The jumps count bytes, so every block keeps its size and position: a shorter Polish
text either becomes two assignments of the same attribute (the first one a filler,
when 12 or more bytes are left) or is padded with U+001F, which every font of this
file draws empty and 1 pixel wide.

Usage:
    patch_tft.py dump  [--tft FILE] [-o table.json]
    patch_tft.py patch [--tft FILE] [--strings pl_strings.json] [-o OUT.tft]
    patch_tft.py selftest [--tft FILE]
"""

import argparse
import hashlib
import json
import os
import re
import struct
import sys
import zlib
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DEFAULT_TFT = os.path.join(REPO, "screen_firmwares", "q1_pro_stable_v2.09.tft")
DEFAULT_STRINGS = os.path.join(HERE, "pl_strings.json")
DEFAULT_OUT = os.path.join(HERE, "build", "q1_pro_stable_v2.09_pl.tft")

# Files this script knows. The offsets were read from the file and are checked again
# on every run.
KNOWN_FILES = {
    "5e4811cf9d639185fa52c30c242649799f1c83897a960e5d47e5ea95e677b831": {
        "name": "q1_pro_stable_v2.09.tft",
        "size": 9676232,
        "usercode_end": 0x7051D0,
        # NUL-padded language names in the pages' attribute data
        "static": [0x6E7381, 0x6F97E8],
        # Cyrillic bytes after a NUL terminator, never displayed
        "ignore": [(0x6E896E, "ский")],
    },
}

LANG_VAR = 0x8  # global variable holding the selected language
LANG_EN = 0
LANG_RU = 6

HEADER1_CRC = 0xC4
HEADER2_START, HEADER2_CRC = 0xC8, 0x18C
SPLIT_MIN = 12  # bytes of an assignment block with an empty text: 4 + 01 + attr + =""

PAD_CHARS = {"us": b"\x1f", "space": b" "}
FILLER = b" "

CYR = re.compile(rb"[\xd0\xd1][\x80-\xbf]")
STRING = rb'"((?:[^"\\]|\\.)*)"'
ASSIGN = re.compile(rb"\A\x01(.{4})=" + STRING + rb"\Z", re.S)
CONCAT = re.compile(rb"\A[\x01\x05].{4}=[\x01\x05].{4}\+" + STRING + rb"\Z", re.S)
IFLANG = re.compile(rb"\A\x09\x00\x04\x05(.{4}),(\d+),1,\x03(.{4})\Z", re.S)
SETLANG = re.compile(rb"\A\x05(.{4})=(\d+)\Z", re.S)


class PatchError(Exception):
    pass


# --- checksums -----------------------------------------------------------------------

_REV8 = bytes(int("{:08b}".format(i)[::-1], 2) for i in range(256))


def _reflect32(x):
    return int("{:032b}".format(x)[::-1], 2)


def crc32_mpeg2(data):
    """CRC-32/MPEG-2 (poly 04C11DB7, init FFFFFFFF, no reflection, no final XOR)."""
    return _reflect32(zlib.crc32(data.translate(_REV8)) ^ 0xFFFFFFFF)


def crc32_words(data):
    """STM32 hardware CRC: little-endian 32-bit words, each fed MSB first."""
    if len(data) % 4:
        raise PatchError("CRC over words needs a multiple of 4 bytes")
    swapped = bytearray(len(data))
    for i in range(4):
        swapped[i::4] = data[3 - i::4]
    return crc32_mpeg2(bytes(swapped))


def crc32_bytes_as_words(data):
    """The headers' CRC: every byte zero-extended to a 32-bit word."""
    return crc32_mpeg2(b"".join(b"\0\0\0" + bytes((b,)) for b in data))


def file_checksum(data):
    return crc32_words(data[:-4]) ^ (data[0x03] ^ data[0x2E] ^ data[0x3C])


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def check_integrity(data, what):
    if u32(data, HEADER1_CRC) != crc32_bytes_as_words(data[:HEADER1_CRC]):
        raise PatchError("%s: header 1 CRC mismatch" % what)
    if u32(data, HEADER2_CRC) != crc32_bytes_as_words(data[HEADER2_START:HEADER2_CRC]):
        raise PatchError("%s: header 2 CRC mismatch" % what)
    if u32(data, len(data) - 4) != file_checksum(data):
        raise PatchError("%s: file checksum mismatch" % what)


# --- user code -----------------------------------------------------------------------


class Block:
    __slots__ = ("offset", "data")

    def __init__(self, offset, data):
        self.offset = offset
        self.data = data

    @property
    def end(self):
        return self.offset + 4 + len(self.data)

    @property
    def body(self):
        return self.offset + 4


def usercode_start(data):
    # resource files address + resource files size
    return u32(data, 0x34) + u32(data, 0x40)


def parse_blocks(data, start, end):
    blocks, offset = [], start
    while offset < end:
        length = u32(data, offset)
        if offset + 4 + length > end:
            raise PatchError("user code block at 0x%x runs past 0x%x" % (offset, end))
        blocks.append(Block(offset, data[offset + 4:offset + 4 + length]))
        offset += 4 + length
    if offset != end:
        raise PatchError("user code ends at 0x%x, expected 0x%x" % (offset, end))
    return blocks


class Literal:
    """A Russian string literal in a statement."""

    def __init__(self, block, kind, match):
        self.block = block
        self.kind = kind  # "assign": attr="text", "concat": x=y+"text"
        self.attr = u32(block.data, 1)
        self.text = match.group(match.lastindex)
        self.start = block.body + match.start(match.lastindex)  # file offset of the text
        self.en = None
        self.where = None

    @property
    def ru(self):
        return self.text.decode("utf-8")


def find_literals(blocks):
    literals = []
    for block in blocks:
        for kind, regex in (("assign", ASSIGN), ("concat", CONCAT)):
            m = regex.match(block.data)
            if m and CYR.search(m.group(m.lastindex)):
                literals.append(Literal(block, kind, m))
                break
    return literals


def _branches(blocks):
    """Language branches: if-block index -> (lang, first stmt index, end index)."""
    by_offset = {b.offset: i for i, b in enumerate(blocks)}
    out = {}
    for i, block in enumerate(blocks):
        m = IFLANG.match(block.data)
        if not m or u32(m.group(1), 0) != LANG_VAR:
            continue
        target = block.end + u32(m.group(3), 0)
        if target not in by_offset:
            raise PatchError("branch at 0x%x skips into a block" % block.offset)
        out[i] = (int(m.group(2)), i + 1, by_offset[target])
    return out


def _assigned_text(blocks, first, last, attr):
    for block in blocks[first:last]:
        m = ASSIGN.match(block.data)
        if m and u32(m.group(1), 0) == attr:
            return m.group(2).decode("utf-8", "replace")
    return None


def pair_english(blocks, literals):
    """Find each literal's English text: same attribute, language 0."""
    branches = _branches(blocks)
    index = {b.offset: i for i, b in enumerate(blocks)}
    # statement index -> if-block index of the language branch containing it
    owner = {}
    for if_i, (lang, first, end) in branches.items():
        for s in range(first, end):
            owner[s] = if_i
    for lit in literals:
        i = index[lit.block.offset]
        if_i = owner.get(i)
        if if_i is not None and branches[if_i][0] == LANG_RU:
            lit.where = "branch"
            # walk back through the chain of adjacent branches
            j = if_i
            while True:
                prev = [k for k, (_, _, end) in branches.items() if end == j]
                if not prev:
                    break
                j = prev[0]
                if branches[j][0] == LANG_EN:
                    lit.en = _assigned_text(blocks, branches[j][1], branches[j][2], lit.attr)
                    break
            continue
        # a handler that selects Russian (lang = 6) and sets texts right away
        for k in range(i - 1, max(i - 40, -1), -1):
            m = SETLANG.match(blocks[k].data)
            if m and u32(m.group(1), 0) == LANG_VAR and int(m.group(2)) == LANG_RU:
                lit.where = "handler"
                break
        else:
            raise PatchError("literal at 0x%x is outside any Russian branch" % lit.start)
        for k, block in enumerate(blocks):
            m = SETLANG.match(block.data)
            if m and u32(m.group(1), 0) == LANG_VAR and int(m.group(2)) == LANG_EN:
                text = _assigned_text(blocks, k + 1, k + 40, lit.attr)
                if text is not None:
                    lit.en = text
                    break


# --- fonts (for width warnings only) ---------------------------------------------------


def font_advances(data):
    """{font name: {code point: advance}} from the fonts' full utf-8 tables."""
    fonts = {}
    for m in re.finditer(rb"(Arial_\d+)_simpleutf-8", data):
        table = m.end()
        advances = {}
        for cp in list(range(0x20, 0x100)) + list(range(0x400, 0x500)) + [0x1F]:
            code, advance = struct.unpack_from("<HB", data, table + 10 * cp)
            if code == cp:
                advances[cp] = advance
        fonts[m.group(1).decode()] = advances
    return fonts


def text_width(advances, text):
    """Width in pixels of the widest line (\\r in a literal starts a new line)."""
    return max(sum(advances.get(ord(c), advances.get(0x20, 0)) for c in line)
               for line in text.split("\\r"))


# --- translation -----------------------------------------------------------------------


def load_translations(path):
    """{Russian text: (Polish bytes, padding side or None)}"""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    table = {}
    for entry in doc["strings"]:
        ru, pl = entry["ru"], entry.get("pl", "")
        if ru in table:
            raise PatchError("%s: duplicate entry %r" % (path, ru))
        if not pl:
            continue
        bad = [c for c in pl.replace("\\r", "") if not (0x20 <= ord(c) < 0x7F) or c in '"\\']
        if bad:
            raise PatchError("%s: %r: only printable ASCII, no \" and no \\ except \\r (%r)" % (path, ru, bad))
        if entry.get("pad") not in (None, "start", "end", "both"):
            raise PatchError("%s: %r: pad must be start, end or both" % (path, ru))
        table[ru] = (pl.encode("ascii"), entry.get("pad"))
    return table


def _pad(text, slack, pad, where):
    if where == "end":
        return text + pad * slack
    if where == "start":
        return pad * slack + text
    left = slack // 2
    return pad * left + text + pad * (slack - left)


def plan_literal(lit, new, pad, pad_where):
    """Bytes replacing the whole block (length fields included, same size).

    Returns (raw, strategy, extra, final literal bytes)."""
    slack = len(lit.text) - len(new)
    if slack < 0:
        raise PatchError("%r -> %r: %d bytes too long" % (lit.ru, new.decode(), -slack))
    head = lit.block.data[:lit.start - lit.block.body]  # statement up to the opening "
    if slack == 0:
        how, extra, text = "exact", 0, new
    elif lit.kind == "assign" and slack >= SPLIT_MIN:
        # [len] 01 attr ="filler"  [len] 01 attr ="text": the same number of bytes
        filler = FILLER * (slack - SPLIT_MIN)
        first = head + filler + b'"'
        second = head + new + b'"'
        raw = struct.pack("<I", len(first)) + first + struct.pack("<I", len(second)) + second
        return raw, "split", len(filler), new
    else:
        where = pad_where or ("end" if lit.kind == "concat" else "both")
        how, extra, text = "pad", slack, _pad(new, slack, pad, where)
    body = head + text + b'"'
    return struct.pack("<I", len(body)) + body, how, extra, text


def apply(data, literals, statics, table, pad):
    out = bytearray(data)
    report = []
    for lit in literals:
        if lit.ru not in table:
            raise PatchError("no Polish text for %r (0x%x)" % (lit.ru, lit.start))
        new, pad_where = table[lit.ru]
        raw, how, extra, final = plan_literal(lit, new, pad, pad_where)
        if len(raw) != lit.block.end - lit.block.offset:
            raise PatchError("internal: block size changed at 0x%x" % lit.block.offset)
        out[lit.block.offset:lit.block.end] = raw
        report.append((lit, new, how, extra, final))
    for offset, ru in statics:
        if ru not in table:
            raise PatchError("no Polish text for %r (static, 0x%x)" % (ru, offset))
        new = table[ru][0]
        raw = ru.encode("utf-8")
        if len(new) > len(raw):
            raise PatchError("%r -> %r: too long for the buffer" % (ru, new.decode()))
        out[offset:offset + len(raw)] = new + b"\0" * (len(raw) - len(new))
    out[-4:] = struct.pack("<I", file_checksum(bytes(out)))
    return bytes(out), report


def read_statics(data, spec):
    statics = []
    for offset in spec["static"]:
        end = data.index(b"\0", offset)
        statics.append((offset, data[offset:end].decode("utf-8")))
    return statics


# --- checks ----------------------------------------------------------------------------


def verify(orig, new, spec, literals, statics, report):
    """Self-checks on the patched file. Raises PatchError on the first failure."""
    if len(new) != len(orig):
        raise PatchError("size changed")
    check_integrity(new, "patched file")
    if new[:HEADER2_CRC + 4] != orig[:HEADER2_CRC + 4]:
        raise PatchError("headers changed")

    allowed = [(lit.block.offset, lit.block.end) for lit in literals]
    allowed += [(off, off + len(ru.encode())) for off, ru in statics]
    allowed.append((len(orig) - 4, len(orig)))
    allowed.sort()
    i, n = 0, len(orig)
    diff_ranges = 0
    for start, end in allowed:
        if orig[i:start] != new[i:start]:
            raise PatchError("unexpected change between 0x%x and 0x%x" % (i, start))
        if orig[start:end] != new[start:end]:
            diff_ranges += 1
        i = max(i, end)
    if orig[i:n] != new[i:n]:
        raise PatchError("unexpected change after 0x%x" % i)

    start, end = usercode_start(orig), spec["usercode_end"]
    old_blocks = parse_blocks(orig, start, end)
    new_blocks = parse_blocks(new, start, end)
    old_bounds = {b.offset for b in old_blocks}
    new_bounds = {b.offset for b in new_blocks}
    if not old_bounds <= new_bounds:
        raise PatchError("block boundaries lost: %s" % sorted(hex(x) for x in old_bounds - new_bounds)[:5])
    split_ranges = [(lit.block.offset, lit.block.end) for lit, _, how, _, _ in report if how == "split"]
    for extra in new_bounds - old_bounds:
        if not any(a < extra < b for a, b in split_ranges):
            raise PatchError("unexpected block boundary at 0x%x" % extra)
    if len(new_bounds - old_bounds) != len(split_ranges):
        raise PatchError("split count mismatch")
    if _branch_targets(new_blocks) != _branch_targets(old_blocks):
        raise PatchError("language branches changed")

    for lit in find_literals(new_blocks):
        raise PatchError("Cyrillic left in a statement at 0x%x" % lit.start)
    ignored = {off for off, _ in spec["ignore"]}
    for m in re.finditer(rb"(?:[\xd0\xd1][\x80-\xbf]){3,}", new[start:end]):
        if start + m.start() not in ignored:
            raise PatchError("Cyrillic left at 0x%x" % (start + m.start()))

    # each patched statement reads back as the Polish text
    texts = {}
    for b in new_blocks:
        m = ASSIGN.match(b.data) or CONCAT.match(b.data)
        if m:
            texts[b.offset] = m.group(m.lastindex)
    for lit, pl, how, _, final in report:
        if how == "split":
            first = texts[lit.block.offset]
            second = next(b for b in new_blocks if lit.block.offset < b.offset < lit.block.end)
            if first.strip(FILLER) or u32(second.data, 1) != lit.attr:
                raise PatchError("split statement wrong at 0x%x" % lit.block.offset)
            got = texts[second.offset]
        else:
            got = texts[lit.block.offset]
        if got != final or pl not in got:
            raise PatchError("read back %r, expected %r at 0x%x" % (got, final, lit.start))
    for offset, ru in statics:
        raw = new[offset:offset + len(ru.encode())]
        if CYR.search(raw) or not raw[:1].strip(b"\0"):
            raise PatchError("static text at 0x%x not replaced" % offset)
    return diff_ranges


def _branch_targets(blocks):
    out = {}
    for b in blocks:
        m = IFLANG.match(b.data)
        if m:
            out[b.offset] = b.end + u32(m.group(3), 0)
    return out


# --- commands --------------------------------------------------------------------------


def load(path):
    with open(path, "rb") as f:
        data = f.read()
    digest = hashlib.sha256(data).hexdigest()
    spec = KNOWN_FILES.get(digest)
    if not spec:
        raise PatchError("%s: unknown file (sha256 %s)" % (path, digest))
    if len(data) != spec["size"]:
        raise PatchError("%s: unexpected size" % path)
    check_integrity(data, path)
    blocks = parse_blocks(data, usercode_start(data), spec["usercode_end"])
    literals = find_literals(blocks)
    pair_english(blocks, literals)
    statics = read_statics(data, spec)
    for off, ru in spec["ignore"]:
        if data[off:off + len(ru.encode())] != ru.encode():
            raise PatchError("ignored bytes at 0x%x differ" % off)
    return data, spec, blocks, literals, statics


def cmd_dump(args):
    data, spec, blocks, literals, statics = load(args.tft)
    fonts = font_advances(data)
    rows = OrderedDict()
    for lit in literals:
        row = rows.setdefault(lit.ru, {"ru": lit.ru, "en": [], "bytes": len(lit.text), "count": 0, "offsets": []})
        row["count"] += 1
        row["offsets"].append("0x%x" % lit.start)
        if lit.en and lit.en not in row["en"]:
            row["en"].append(lit.en)
    for off, ru in statics:
        row = rows.setdefault(ru, {"ru": ru, "en": [], "bytes": len(ru.encode()), "count": 0, "offsets": []})
        row["count"] += 1
        row["offsets"].append("0x%x (static)" % off)
    widest = max(fonts.values(), key=len)
    for row in rows.values():
        row["ru_px_arial20"] = text_width(fonts.get("Arial_20", widest), row["ru"])
    out = {"file": spec["name"], "literals": len(literals), "unique": len(rows), "strings": list(rows.values())}
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("%d literals, %d static, %d unique -> %s" % (len(literals), len(statics), len(rows), args.output))
    else:
        print(text)


def cmd_patch(args):
    data, spec, blocks, literals, statics = load(args.tft)
    table = load_translations(args.strings)
    patched, report = apply(data, literals, statics, table, PAD_CHARS[args.pad_char])
    ranges = verify(data, patched, spec, literals, statics, report)

    fonts = font_advances(data)
    counts = {}
    for _, _, how, _, _ in report:
        counts[how] = counts.get(how, 0) + 1
    print("%d texts: %s; %d static; %d changed ranges" % (
        len(report), ", ".join("%s %d" % kv for kv in sorted(counts.items())), len(statics), ranges))
    wider = []
    for lit, new, how, extra, final in report:
        shown = final.decode("ascii").replace("\x1f", "")
        pad_px = extra if how == "pad" and args.pad_char == "us" else 0
        over = []
        for name, adv in sorted(fonts.items()):
            budget = max(text_width(adv, lit.ru), text_width(adv, lit.en or ""))
            width = text_width(adv, shown) + pad_px
            if width > budget:
                over.append((width - budget, 100 * (width - budget) // budget, name))
        if over and (lit.ru, new) not in [(w[0], w[1]) for w in wider]:
            wider.append((lit.ru, new, max(over)))
        if args.verbose:
            print("  0x%06x %-6s %2d  %s -> %s" % (lit.start, how, extra, lit.ru, new.decode()))
    if wider:
        print("wider than both the Russian and the English text (worst font):")
    for ru, pl, (px, pct, name) in wider:
        print("  +%2d px (+%2d%%, %s)  %s -> %s" % (px, pct, name, ru, pl.decode()))

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    tmp = args.output + ".tmp"
    with open(tmp, "wb") as f:
        f.write(patched)
    # check what actually landed on disk before it gets the final name
    with open(tmp, "rb") as f:
        written = f.read()
    if written != patched or len(written) != spec["size"]:
        os.remove(tmp)
        raise PatchError("written file differs from the patched data")
    verify(data, written, spec, literals, statics, report)
    os.replace(tmp, args.output)
    print("written %s (%d bytes, sha256 %s)" % (args.output, len(written), hashlib.sha256(written).hexdigest()))


def cmd_selftest(args):
    """A patch that keeps every text must give back the original file, byte for byte."""
    data, spec, blocks, literals, statics = load(args.tft)
    identity = {lit.ru: (lit.text, None) for lit in literals}
    identity.update({ru: (ru.encode(), None) for _, ru in statics})
    out, report = apply(data, literals, statics, identity, PAD_CHARS["us"])
    if out != data:
        raise PatchError("identity patch changed the file")
    if any(how != "exact" for _, _, how, _, _ in report):
        raise PatchError("identity patch used a non-exact strategy")
    branched = sum(1 for lit in literals if lit.where == "branch")
    paired = sum(1 for lit in literals if lit.en)
    print("ok: identity patch is byte-identical (checksum reproduced); %d blocks, %d literals "
          "(%d in Russian branches, %d with English text), %d static"
          % (len(blocks), len(literals), branched, paired, len(statics)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("dump", "patch", "selftest"):
        p = sub.add_parser(name)
        p.add_argument("--tft", default=DEFAULT_TFT, help="original firmware (default: %(default)s)")
        if name == "dump":
            p.add_argument("-o", "--output", help="write the table here instead of stdout")
        if name == "patch":
            p.add_argument("--strings", default=DEFAULT_STRINGS)
            p.add_argument("-o", "--output", default=DEFAULT_OUT)
            p.add_argument("--pad-char", choices=sorted(PAD_CHARS), default="us",
                           help="padding for short texts: U+001F (1 px, default) or space")
            p.add_argument("-v", "--verbose", action="store_true", help="list every text")
    args = parser.parse_args(argv)
    try:
        {"dump": cmd_dump, "patch": cmd_patch, "selftest": cmd_selftest}[args.command](args)
    except PatchError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
