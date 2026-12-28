"""Pack GSUB lookups and report the space remaining in a compiled font."""

import argparse
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from struct import pack, pack_into, unpack_from
from typing import Any, cast

from fontTools.ttLib import TTFont
from fontTools.ttLib.tables import otTables as _ot
from fontTools.ttLib.tables.otBase import CountReference, OTTableWriter

from src import ROOT

# fontTools creates most otTables classes dynamically.
ot = cast(Any, _ot)


def lookup_head_bytes(index_count: int, record_lengths: list[int]) -> int:
    """Bytes preceding the last lookup record in the packer's chosen order."""
    return 2 + 2 * index_count + sum(record_lengths[:-1])


LOOKUP_HEAD_LIMIT = 65534  # Last record begins at an even Offset16 address.


class SharedCoverage(ot.Coverage):
    """Encode a reusable glyph set once, even in long chains of wildcards."""

    encoded: bytes | None

    def compile(self, writer: OTTableWriter, font: TTFont) -> None:
        if self.encoded is None:
            data = OTTableWriter(tableTag="GSUB")
            super().compile(data, font)
            self.encoded = data.getAllData()
        writer.writeData(self.encoded)


class ExtensionBodies:
    """Share whole subtables globally and their children within Offset16 reach."""

    def __init__(self, font: TTFont) -> None:
        self.font = font
        self.ids: dict[tuple[int, bytes], int] = {}
        self.data = bytearray()
        self.offsets: list[int] = []
        self.batch = OTTableWriter(tableTag="GSUB")
        self.size = 0

    def add(self, subtable: Any) -> tuple[int, int]:
        writer = OTTableWriter(tableTag="GSUB")
        writer["LookupType"] = CountReference({"type": None}, "type")
        subtable.ExtSubTable.compile(writer, self.font)
        kind, encoded = subtable.ExtensionLookupType, writer.getAllData()
        key = kind, encoded
        if key not in self.ids:
            # The independent encodings bound the batch size before sharing.
            # A larger subtable that compiled on its own stays on its own.
            if self.size + len(encoded) > 65535:
                self.flush()
            self.ids[key] = len(self.ids)
            self.batch.writeSubTable(writer, offsetSize=4)
            self.size += len(encoded)
        return kind, self.ids[key]

    def flush(self) -> None:
        count = len(self.ids) - len(self.offsets)
        if not count:
            return
        # FontTools interns equal coverage, class and sequence tables within
        # this temporary root. Strip its offset array after locating the bodies.
        chunk = self.batch.getAllData()
        base = len(self.data) - 4 * count
        self.offsets.extend(base + pos for pos in unpack_from(f">{count}I", chunk))
        self.data.extend(chunk[4 * count :])
        self.batch = OTTableWriter(tableTag="GSUB")
        self.size = 0


class PackedLookupList(ot.LookupList):
    """Keep both sets of 16-bit offsets in reach in a large GSUB.

    Replaying a program needs new lookup indices, not copies of its bytecode.
    Share identical lookup records, then place as many 8-byte extension
    headers as possible between them. Only the extension body is addressed
    by a 32-bit offset. Substitution order is always the original index order.
    """

    def compile(self, writer: OTTableWriter, font: TTFont) -> None:
        bodies = ExtensionBodies(font)
        keys = {}
        entries = []
        for lookup in self.Lookup:
            assert lookup.LookupType == 7
            if id(lookup) not in keys:
                keys[id(lookup)] = (
                    lookup.LookupFlag,
                    getattr(lookup, "MarkFilteringSet", None),
                    tuple(map(bodies.add, lookup.SubTable)),
                )
            entries.append(keys[id(lookup)])
        bodies.flush()

        # Only the start of the last record needs to fit in the first
        # window. Put the largest record there, and keep the long runs of
        # extension headers close to their multi-subtable owners.
        unique = sorted(dict.fromkeys(entries), key=lambda k: len(k[2]) + (k[1] is not None))
        head = bytearray(2 + 2 * len(entries))
        record_lengths = [
            6 + 2 * len(subtables) + 2 * (filt is not None) for _, filt, subtables in unique
        ]
        room = LOOKUP_HEAD_LIMIT - lookup_head_bytes(len(entries), record_lengths)
        if room < 0:
            raise ValueError("Too many GSUB lookup records for Offset16")
        positions = {}
        headers = []
        pending = {}
        uses = Counter(sub for _, _, subtables in unique for sub in subtables)
        for key in unique:
            flags, filt, subtables = key
            pos = positions[key] = len(head)
            head.extend(pack(">HHH", 7, flags, len(subtables)))
            head.extend(bytes(2 * len(subtables)))
            if filt is not None:
                head.extend(pack(">H", filt))
            for i, sub in enumerate(subtables):
                # Offset16 is unsigned. A header shared by several lookups
                # must follow the last of them. Spend spare space on private
                # headers and queue the rest in first-reference order.
                if room >= 8 and uses[sub] == 1:
                    headers.append((pos, i, sub, len(head)))
                    head.extend(bytes(8))
                    room -= 8
                else:
                    pending.setdefault(sub, []).append((pos, i))
        for sub, refs in pending.items():
            headers.extend((pos, i, sub, len(head)) for pos, i in refs)
            head.extend(bytes(8))

        pack_into(
            f">{1 + len(entries)}H",
            head,
            0,
            len(entries),
            *(positions[k] for k in entries),
        )
        for pos, i, (kind, body), offset in headers:
            if offset - pos > 65535:
                raise ValueError(f"GSUB extension offset {offset - pos} exceeds Offset16")
            pack_into(">H", head, pos + 6 + i * 2, offset - pos)
            pack_into(">HHI", head, offset, 1, kind, len(head) + bodies.offsets[body] - offset)
        head.extend(bodies.data)
        writer.writeData(bytes(head))


@dataclass(frozen=True)
class Capacity:
    glyphs: int
    post_custom_remaining: int | None
    gsub_bytes: int
    lookup_indices: int
    lookup_records: int
    referenced_subtables: int
    lookup_head_bytes: int
    reorder_space: int
    max_extension_offset: int
    glyph_groups: dict[str, int]
    gsub_prefix_bytes: int
    gsub_lookup_metadata_bytes: int
    gsub_lookup_body_bytes: int
    gsub_trailing_bytes: int


@dataclass(frozen=True)
class RomCapacity:
    shell_bytes: int
    brainfuck_bytes: int
    separator_bytes: int
    remaining_bytes: int


def rom_capacity() -> RomCapacity:
    """Measure the current source images under the linker's strict boundary."""
    from src.machine import brainfuck
    from src.machine.isa import BASE, SIZE
    from src.machine.shell import assemble

    shell = len(assemble().link())
    bf = len(brainfuck.assemble().link(shell + 1))
    return RomCapacity(shell, bf, 1, SIZE - BASE - 1 - shell - 1 - bf)


def group_glyph_names(names: list[str]) -> dict[str, int]:
    """Group names by the prefix before their first digit, dot or underscore."""
    return dict(Counter(re.split(r"[._0-9]", name, maxsplit=1)[0] or name for name in names))


def post_name_capacity(post: bytes) -> int | None:
    """Count custom name slots still addressable by a format 2 post index."""
    if unpack_from(">I", post)[0] != 0x00020000:
        return None
    count = unpack_from(">H", post, 32)[0]
    indices = unpack_from(f">{count}H", post, 34)
    # The string array may contain entries that no glyph references.
    pos, names = 34 + 2 * count, 0
    while pos < len(post):
        pos += 1 + post[pos]
        names += 1
    if pos != len(post):
        raise ValueError("Truncated post format 2 name array")
    if names < max(indices, default=257) - 257:
        raise ValueError("Missing post format 2 names")
    return max(0, 65536 - 258 - names)


def inspect(path: str | Path) -> Capacity:
    """Read table bytes, retaining shared lookup offsets in the measurement."""
    with TTFont(path, lazy=True) as font:
        glyphs = unpack_from(">H", font.getTableData("maxp"), 4)[0]
        groups = group_glyph_names(font.getGlyphOrder())
        post = font.getTableData("post")
        gsub = font.getTableData("GSUB")

    lookup_list = unpack_from(">H", gsub, 8)[0]
    count = unpack_from(">H", gsub, lookup_list)[0]
    offsets = unpack_from(f">{count}H", gsub, lookup_list + 2)
    lengths, subtables, max_extension, body_offsets = [], {}, 0, []
    # The physical order is the order used by PackedLookupList. The final
    # record is omitted by its head-space formula even if it is not shortest.
    for offset in sorted(set(offsets)):
        start = lookup_list + offset
        kind, flags, n = unpack_from(">HHH", gsub, start)
        if kind != 7:
            raise ValueError("Capacity report requires extension GSUB lookups")
        sub_offsets = unpack_from(f">{n}H", gsub, start + 6)
        for sub_offset in sub_offsets:
            extension = start + sub_offset
            body_offsets.append(extension + unpack_from(">I", gsub, extension + 4)[0])
        lengths.append(6 + 2 * n + 2 * bool(flags & 0x10))
        subtables[offset] = n
        max_extension = max(max_extension, max(sub_offsets, default=0))
    head = lookup_head_bytes(count, lengths)
    version = unpack_from(">I", gsub)[0]
    variations = unpack_from(">I", gsub, 10)[0] if version >= 0x00010001 else 0
    tail_start = variations or len(gsub)
    body_start = min(body_offsets, default=tail_start)
    if not lookup_list <= body_start <= tail_start <= len(gsub):
        raise ValueError("Unsupported GSUB table order for capacity report")
    return Capacity(
        glyphs,
        post_name_capacity(post),
        len(gsub),
        count,
        len(lengths),
        sum(subtables[offset] for offset in offsets),
        head,
        LOOKUP_HEAD_LIMIT - head,
        max_extension,
        groups,
        lookup_list,
        body_start - lookup_list,
        tail_start - body_start,
        len(gsub) - tail_start,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=ROOT / "build/opentype-os.ttf")
    args = parser.parse_args()
    data = inspect(args.path)
    print(f"Font: {args.path}")
    print(f"Glyphs: {data.glyphs} / 65535; remaining: {65535 - data.glyphs}")
    if data.post_custom_remaining is None:
        print("post format 2 custom name capacity: not applicable")
    else:
        print(f"post format 2 additional custom names: {data.post_custom_remaining}")
    print(f"GSUB: {data.gsub_bytes} bytes")
    print(
        f"GSUB regions: prefix {data.gsub_prefix_bytes}, "
        f"lookup metadata {data.gsub_lookup_metadata_bytes}, "
        f"lookup bodies {data.gsub_lookup_body_bytes}, "
        f"trailing {data.gsub_trailing_bytes} bytes"
    )
    print(
        "Largest glyph name prefixes (top 20): "
        + ", ".join(
            f"{name}={count}"
            for name, count in sorted(
                data.glyph_groups.items(), key=lambda item: (-item[1], item[0])
            )[:20]
        )
    )
    rom = rom_capacity()
    print(
        f"Current source ROM: shell {rom.shell_bytes}, Brainfuck {rom.brainfuck_bytes}, "
        f"separator {rom.separator_bytes}, remaining {rom.remaining_bytes} bytes"
    )
    print(f"Lookup indices: {data.lookup_indices}; physical records: {data.lookup_records}")
    print(f"Referenced subtables: {data.referenced_subtables} / 16384 (exclusive)")
    print(f"LookupList required head: {data.lookup_head_bytes} / {LOOKUP_HEAD_LIMIT} bytes")
    print(f"Space for rearranged extension headers: {data.reorder_space} bytes")
    print(f"Maximum extension Offset16: {data.max_extension_offset} / 65535")


if __name__ == "__main__":
    main()
