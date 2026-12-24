"""Small GSUB assembler. All matching and state transitions run at shaping time."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from struct import pack, pack_into
from typing import Any, cast

from fontTools.otlLib.builder import (
    buildLookup,
    buildMarkGlyphSetsDef,
    buildMultipleSubstSubtable,
    buildSingleSubstSubtable,
)
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as _ot
from fontTools.ttLib.tables.otBase import BaseTable, CountReference, OTTableWriter

# fontTools creates most otTables classes dynamically.
ot = cast(Any, _ot)
GlyphSet = str | Iterable[str]
FeatureTags = str | tuple[str, ...] | None


def record[T](cls: type[T], **fields: object) -> T:
    instance = cls()
    vars(instance).update(fields)
    return instance


class SharedCoverage(ot.Coverage):
    """Encode a reusable glyph set once, even in long chains of wildcards."""

    encoded: bytes | None

    def compile(self, writer: OTTableWriter, font: TTFont) -> None:
        if self.encoded is None:
            data = OTTableWriter(tableTag="GSUB")
            super().compile(data, font)
            self.encoded = data.getAllData()
        writer.writeData(self.encoded)


class PackedLookupList(ot.LookupList):
    """Keep both sets of 16-bit offsets in reach in a large GSUB.

    Replaying a program needs new lookup indices, not copies of its bytecode.
    Share identical lookup records, then place as many 8-byte extension
    headers as possible between them. Only the extension body is addressed
    by a 32-bit offset. Substitution order is always the original index order.
    """

    def compile(self, writer: OTTableWriter, font: TTFont) -> None:
        def encode(st: Any) -> tuple[int, bytes]:
            # Give each subtable its own local 16-bit offset space. FontTools
            # still chooses the coverage, mapping and sequence encodings.
            w = OTTableWriter(tableTag="GSUB")
            w["LookupType"] = CountReference({"type": None}, "type")
            st.ExtSubTable.compile(w, font)
            return st.ExtensionLookupType, w.getAllData()

        keys = {}
        entries = []
        for lookup in self.Lookup:
            assert lookup.LookupType == 7
            if id(lookup) not in keys:
                keys[id(lookup)] = (
                    lookup.LookupFlag,
                    getattr(lookup, "MarkFilteringSet", None),
                    tuple(map(encode, lookup.SubTable)),
                )
            entries.append(keys[id(lookup)])

        # Place large records first so that the last lookup is cheap to
        # address, even when the remaining headers fill the second 64 KiB.
        unique = sorted(dict.fromkeys(entries), key=lambda k: -len(k[2]))
        head = bytearray(2 + 2 * len(entries))
        room = (
            65534
            - len(head)
            - sum(
                6 + 2 * len(subtables) + 2 * (filt is not None)
                for _, filt, subtables in unique[:-1]
            )
        )
        if room < 0:
            raise ValueError("Too many GSUB lookup records for Offset16")
        positions = {}
        headers = []
        pending = []
        for key in unique:
            flags, filt, subtables = key
            pos = positions[key] = len(head)
            head.extend(pack(">HHH", 7, flags, len(subtables)))
            head.extend(bytes(2 * len(subtables)))
            if filt is not None:
                head.extend(pack(">H", filt))
            for i, sub in enumerate(subtables):
                if room >= 8:
                    headers.append((pos, i, sub, len(head)))
                    head.extend(bytes(8))
                    room -= 8
                else:
                    pending.append((pos, i, sub))
        for pos, i, sub in pending:
            headers.append((pos, i, sub, len(head)))
            head.extend(bytes(8))

        pack_into(
            f">{1 + len(entries)}H",
            head,
            0,
            len(entries),
            *(positions[k] for k in entries),
        )
        bodies = {}
        for pos, i, sub, offset in headers:
            if offset - pos > 65535:
                raise ValueError(f"GSUB extension offset {offset - pos} exceeds Offset16")
            if sub not in bodies:
                bodies[sub] = len(head)
                head.extend(sub[1])
            pack_into(">H", head, pos + 6 + i * 2, offset - pos)
            pack_into(">HHI", head, offset, 1, sub[0], bodies[sub] - offset)
        writer.writeData(bytes(head))


class Assembler:
    def __init__(self) -> None:
        self.marks: set[str] = set()
        self.glyphs: dict[str, tuple[str, int, int, int]] = {".notdef": ("", 600, 0, 0)}
        self.lookups: list[Any] = []
        self.features: dict[str, list[int]] = {"rlig": [], "calt": []}
        self.coverages: dict[tuple[str, ...], SharedCoverage] = {}
        self.filters: list[frozenset[str]] = []
        self.filter_ids: dict[frozenset[str], int] = {}
        self.actions: dict[tuple[tuple[str, str], ...], int] = {}

    def glyph(
        self,
        name: str,
        text: str = "",
        width: int = 0,
        x: int = 0,
        y: int = 0,
        internal: bool = True,
    ) -> str:
        self.glyphs.setdefault(name, (text, width, x, y))
        if internal:
            self.marks.add(name)
        return name

    def cov(self, names: GlyphSet) -> SharedCoverage:
        key = (names,) if isinstance(names, str) else tuple(names)
        if key not in self.coverages:
            self.coverages[key] = record(SharedCoverage, glyphs=key)
        return self.coverages[key]

    def add(
        self,
        tables: Sequence[BaseTable | None],
        visible: Iterable[str] | None = None,
        tag: FeatureTags = "rlig",
    ) -> int:
        filt = None
        if visible is not None:
            visible_set = frozenset(visible)
            filt = self.filter_ids.setdefault(visible_set, len(self.filters))
            if filt == len(self.filters):
                self.filters.append(visible_set)
        idx = len(self.lookups)
        lookup = buildLookup(tables, markFilterSet=filt, table="GSUB", extension=True)
        assert lookup
        self.lookups.append(lookup)
        if tag:
            for name in (tag,) if isinstance(tag, str) else tag:
                self.features.setdefault(name, []).append(idx)
        return idx

    def replay(self, index: int) -> None:
        """Run a lookup at the current point in rlig with a fresh index."""
        self.features["rlig"].append(len(self.lookups))
        self.lookups.append(self.lookups[index])

    def repeat(self, start: int, end: int, times: int = 1) -> None:
        """Append copies of the current rlig[start:end] program at this point."""
        entries = self.features["rlig"]
        for index in entries[start:end] * times:
            self.replay(index)

    def single(self, mapping: dict[str, str], tag: FeatureTags = None) -> int:
        key = tuple(mapping.items())
        if tag or key not in self.actions:
            self.actions[key] = self.add([buildSingleSubstSubtable(mapping)], tag=tag)
        return self.actions[key]

    def multi(self, mapping: dict[str, list[str]], tag: FeatureTags = "rlig") -> int:
        return self.add([buildMultipleSubstSubtable(mapping)], tag=tag)

    def chain(
        self,
        inputs: Iterable[GlyphSet],
        actions: Iterable[tuple[int, int]],
        back: Iterable[GlyphSet] = (),
        ahead: Iterable[GlyphSet] = (),
    ) -> BaseTable:
        # Backtrack is stored nearest first. A single marked input glyph ensures
        # that the next position sees the updated left context in this pass.
        return record(
            ot.ChainContextSubst,
            Format=3,
            BacktrackCoverage=list(map(self.cov, back)),
            InputCoverage=list(map(self.cov, inputs)),
            LookAheadCoverage=list(map(self.cov, ahead)),
            SubstLookupRecord=[
                record(ot.SubstLookupRecord, SequenceIndex=i, LookupListIndex=k) for i, k in actions
            ],
        )

    def rule(
        self,
        subject: GlyphSet,
        lookup: int,
        back: Iterable[GlyphSet] = (),
        ahead: Iterable[GlyphSet] = (),
    ) -> BaseTable:
        return self.chain([subject], [(0, lookup)], back, ahead)

    def compact(self) -> None:
        """Share disjoint nested single substitutions to fit 16-bit offsets.

        A nested action can share other keys only when every caller
        supplies one of its own keys. A previous write to the subject,
        a non-single action, or a partial mapping invalidates that proof.
        """
        direct = {id(self.lookups[k]) for ls in self.features.values() for k in ls}
        eligible = {
            k: lookup.SubTable[0].ExtSubTable.mapping
            for k, lookup in enumerate(self.lookups)
            if id(lookup) not in direct
            and not lookup.LookupFlag
            and len(lookup.SubTable) == 1
            and isinstance(lookup.SubTable[0].ExtSubTable, ot.SingleSubst)
        }
        for lookup in self.lookups:
            for st in lookup.SubTable:
                rule = st.ExtSubTable
                touched = set()
                uncertain = False
                for action in getattr(rule, "SubstLookupRecord", []):
                    pos, k = action.SequenceIndex, action.LookupListIndex
                    if k in eligible and (
                        uncertain
                        or pos in touched
                        or not all(g in eligible[k] for g in rule.InputCoverage[pos].glyphs)
                    ):
                        del eligible[k]
                    touched.add(pos)
                    if not isinstance(self.lookups[k].SubTable[0].ExtSubTable, ot.SingleSubst):
                        uncertain = True

        positions, groups, retained, index = {}, [], [], {}
        for old, lookup in enumerate(self.lookups):
            if old in eligible:
                mapping = eligible[old]
                rank = max(positions.get(key, 0) for key in mapping)
                # A Format 2 mapping and explicit coverage take 10 + 4n bytes.
                while rank < len(groups) and (
                    len(retained[groups[rank]].SubTable[0].ExtSubTable.mapping) + len(mapping)
                    > 16380
                ):
                    rank += 1
                positions.update(dict.fromkeys(mapping, rank + 1))
                if rank == len(groups):
                    groups.append(len(retained))
                    retained.append(lookup)
                index[old] = groups[rank]
                shared = retained[index[old]].SubTable[0].ExtSubTable.mapping
                shared.update(mapping)
            else:
                index[old] = len(retained)
                retained.append(lookup)
        seen = set()
        for lookup in retained:
            for st in lookup.SubTable:
                for action in getattr(st.ExtSubTable, "SubstLookupRecord", []):
                    if id(action) not in seen:
                        action.LookupListIndex = index[action.LookupListIndex]
                        seen.add(id(action))
        for tag, entries in self.features.items():
            self.features[tag] = [index[i] for i in entries]
        self.lookups = retained

    def _share_replays(self) -> None:
        """Reduce the subtable count that HarfBuzz validates on repeated passes.

        HarfBuzz 15.2 rejects 16,384 referenced subtables, even when the
        bytes are shared. Keep the first pass intact. On later passes call
        the same lookup on each eligible glyph with the same mark filter.
        Only single-input chains preserve the cursor position this way.
        """
        uses = defaultdict(list)
        for index, lookup in enumerate(self.lookups):
            # Even a two-rule lookup can occur 1,024 times in the blitter.
            if len(lookup.SubTable) > 1:
                uses[id(lookup)].append(index)
        for indices in uses.values():
            if len(indices) < 3:
                continue
            lookup = self.lookups[indices[0]]
            rules = [st.ExtSubTable for st in lookup.SubTable]
            if not all(
                isinstance(r, ot.ChainContextSubst) and r.Format == 3 and len(r.InputCoverage) == 1
                for r in rules
            ):
                continue
            subjects = dict.fromkeys(g for r in rules for g in r.InputCoverage[0].glyphs)
            dispatch = buildLookup(
                [self.rule(subjects, indices[0])],
                flags=lookup.LookupFlag,
                markFilterSet=getattr(lookup, "MarkFilteringSet", None),
                table="GSUB",
                extension=True,
            )
            for index in indices[1:]:
                self.lookups[index] = dispatch

    def pack_classes(self) -> None:
        """Merge disjoint contextual rules into class-based GSUB subtables.

        The framebuffer needs more rules than two 16-bit offset windows can
        address separately. Preserve rule order within each leading class.
        Split runs at overlap boundaries so a trailing catch-all doesn't
        force the entire lookup back to individual Format 3 subtables.
        """
        seen = set()
        for lookup in self.lookups:
            if id(lookup) in seen or len(lookup.SubTable) < 2:
                continue
            seen.add(id(lookup))
            rules = [st.ExtSubTable for st in lookup.SubTable]
            if not all(isinstance(r, ot.ChainContextSubst) and r.Format == 3 for r in rules):
                continue
            lookup.SubTable = self._pack_runs(lookup.SubTable)

    def _pack_runs(self, subtables):
        if len(subtables) < 2:
            return subtables
        packed = self._classes([st.ExtSubTable for st in subtables])
        if packed:
            subtables[0].ExtSubTable = packed
            return subtables[:1]
        mid = len(subtables) // 2
        return self._pack_runs(subtables[:mid]) + self._pack_runs(subtables[mid:])

    def _classes(self, rules):
        defs, codes = {}, {}
        for kind in ("Backtrack", "Input", "LookAhead"):
            members, ids = {}, {}
            for rule in rules:
                for coverage in getattr(rule, kind + "Coverage"):
                    if id(coverage) in ids:
                        continue
                    glyphs = coverage.glyphs
                    if (
                        not glyphs
                        or len(glyphs) + len(members) > 6000
                        or any(g in members for g in glyphs)
                    ):
                        return None
                    ids[id(coverage)] = len(ids) + 1
                    members.update(dict.fromkeys(glyphs, ids[id(coverage)]))
            defs[kind + "ClassDef"] = record(ot.ClassDef, classDefs=members)
            codes[kind] = ids
        sets = [None] * (1 + len(codes["Input"]))
        first = {}
        for rule in rules:
            head = rule.InputCoverage[0]
            first.update(dict.fromkeys(head.glyphs))
            key = codes["Input"][id(head)]
            if sets[key] is None:
                sets[key] = record(ot.ChainSubClassSet, ChainSubClassRule=[])
            sets[key].ChainSubClassRule.append(
                record(
                    ot.ChainSubClassRule,
                    Backtrack=[codes["Backtrack"][id(c)] for c in rule.BacktrackCoverage],
                    Input=[codes["Input"][id(c)] for c in rule.InputCoverage[1:]],
                    LookAhead=[codes["LookAhead"][id(c)] for c in rule.LookAheadCoverage],
                    SubstLookupRecord=rule.SubstLookupRecord,
                )
            )
        return record(
            ot.ChainContextSubst, Format=2, Coverage=self.cov(first), ChainSubClassSet=sets, **defs
        )

    def install(self, font: TTFont) -> None:
        self.compact()
        self.pack_classes()
        # A class-packed lookup already has a single subtable. Wrapping it
        # in a replay dispatcher would cost an extra call per painted pixel.
        self._share_replays()
        ids = font.getReverseGlyphMap()
        for cov in self.coverages.values():
            cov.glyphs = sorted(set(cov.glyphs), key=ids.__getitem__)
            cov.encoded = None
        gdef: Any = newTable("GDEF")
        gdef.table = record(
            ot.GDEF,
            Version=0x00010002,
            GlyphClassDef=record(ot.ClassDef, classDefs={g: 3 for g in self.marks}),
            AttachList=None,
            LigCaretList=None,
            MarkAttachClassDef=None,
            MarkGlyphSetsDef=buildMarkGlyphSetsDef(self.filters, ids),
        )
        font["GDEF"] = gdef
        features = [
            record(
                ot.FeatureRecord,
                FeatureTag=t,
                Feature=record(ot.Feature, FeatureParams=None, LookupListIndex=ls),
            )
            for t, ls in sorted(self.features.items())
            if ls
        ]
        lang = record(
            ot.LangSys,
            LookupOrder=None,
            ReqFeatureIndex=65535,
            FeatureIndex=list(range(len(features))),
        )
        script = record(ot.Script, DefaultLangSys=lang, LangSysRecord=[])
        scripts = [record(ot.ScriptRecord, ScriptTag=s, Script=script) for s in ("DFLT", "latn")]
        gsub: Any = newTable("GSUB")
        gsub.table = record(
            ot.GSUB,
            Version=0x00010000,
            ScriptList=record(ot.ScriptList, ScriptRecord=scripts),
            FeatureList=record(ot.FeatureList, FeatureRecord=features),
            LookupList=record(PackedLookupList, Lookup=self.lookups),
        )
        font["GSUB"] = gsub
