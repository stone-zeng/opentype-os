"""Small GSUB assembler. All matching and state transitions run at shaping time."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, cast

from fontTools.otlLib.builder import (
    buildLookup,
    buildMarkGlyphSetsDef,
    buildMultipleSubstSubtable,
    buildSingleSubstSubtable,
)
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables import otTables as _ot
from fontTools.ttLib.tables.otBase import BaseTable

from src.font.packing import PackedLookupList, SharedCoverage

# fontTools creates most otTables classes dynamically.
ot = cast(Any, _ot)
type GlyphSet = str | Iterable[str]
type FeatureTags = str | tuple[str, ...] | None

# A format 2 SingleSubst or MultipleSubst needs at most 10 fixed bytes
# beyond the per-glyph costs below (including a format 1 coverage). All
# internal offsets must fit in an unsigned 16-bit integer.
_SUBTABLE_PAYLOAD_LIMIT = (1 << 16) - 1 - 10


def record[T](cls: type[T], **fields: object) -> T:
    instance = cls()
    vars(instance).update(fields)
    return instance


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
        key = tuple(sorted(mapping.items()))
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
        """Share scoped nested substitutions to fit 16-bit offsets.

        A partial mapping must still miss every unmapped glyph its callers
        can supply. Keep those keys out of the entire bin. An unknown
        subject after an earlier action still rules out sharing.
        """
        direct = {id(self.lookups[k]) for ls in self.features.values() for k in ls}
        eligible = {
            k: lookup.SubTable[0].ExtSubTable.mapping
            for k, lookup in enumerate(self.lookups)
            if id(lookup) not in direct
            and not lookup.LookupFlag
            and len(lookup.SubTable) == 1
            and isinstance(lookup.SubTable[0].ExtSubTable, (ot.SingleSubst, ot.MultipleSubst))
        }
        local_cache: dict[int, bool] = {}
        visiting: set[int] = set()
        misses: dict[int, set[str]] = defaultdict(set)

        def _is_local_1to1(k: int) -> bool:
            if k in local_cache:
                return local_cache[k]
            if k in visiting:
                return False
            visiting.add(k)
            lookup = self.lookups[k]
            result = bool(lookup.SubTable)
            for st in lookup.SubTable:
                sub = st.ExtSubTable
                if isinstance(sub, ot.SingleSubst):
                    continue
                elif isinstance(sub, ot.MultipleSubst):
                    if all(len(seq) == 1 for seq in sub.mapping.values()):
                        continue
                elif (
                    isinstance(sub, ot.ChainContextSubst)
                    and sub.Format == 3
                    and len(sub.InputCoverage) == 1
                    and all(
                        action.SequenceIndex == 0 and _is_local_1to1(action.LookupListIndex)
                        for action in sub.SubstLookupRecord
                    )
                ):
                    continue
                result = False
                break
            visiting.remove(k)
            local_cache[k] = result
            return result

        seen = set()
        for lookup in self.lookups:
            if id(lookup) in seen:
                continue
            seen.add(id(lookup))
            for st in lookup.SubTable:
                rule = st.ExtSubTable
                records = getattr(rule, "SubstLookupRecord", [])
                if not records or not hasattr(rule, "InputCoverage"):
                    continue
                possible: list[set[str] | None] = [set(cov.glyphs) for cov in rule.InputCoverage]
                for action in records:
                    pos, k = action.SequenceIndex, action.LookupListIndex
                    if k in eligible:
                        if pos >= len(possible) or possible[pos] is None:
                            del eligible[k]
                        elif not possible[pos] <= eligible[k].keys():
                            misses[k].update(possible[pos] - eligible[k].keys())
                    target = self.lookups[k]
                    if (
                        not target.LookupFlag
                        and len(target.SubTable) == 1
                        and isinstance(target.SubTable[0].ExtSubTable, ot.SingleSubst)
                    ):
                        mapping = target.SubTable[0].ExtSubTable.mapping
                        if pos < len(possible) and possible[pos] is not None:
                            possible[pos] = {mapping.get(g, g) for g in possible[pos]}
                    elif _is_local_1to1(k):
                        if pos < len(possible):
                            possible[pos] = None
                    else:
                        for p in range(pos, len(possible)):
                            possible[p] = None

        def size(kind: type[Any], mapping: Mapping[str, Any]) -> int:
            # Bound coverage and sequence offsets as well as mapping data.
            if kind is ot.SingleSubst:
                return 4 * len(mapping)
            return sum(6 + 2 * len(seq) for seq in mapping.values())

        retained, index = [], {}
        for kind in (ot.SingleSubst, ot.MultipleSubst):
            bins: list[tuple[int, dict[str, Any], int, set[str]]] = []
            items = [
                (old, eligible[old])
                for old in eligible
                if type(self.lookups[old].SubTable[0].ExtSubTable) is kind
            ]
            for old, mapping in sorted(items, key=lambda item: (-len(item[1]), item[0])):
                mapping_size = size(kind, mapping)
                for bin_no, (retained_idx, bin_mapping, bin_size, excluded) in enumerate(bins):
                    if not mapping.keys().isdisjoint(excluded) or not bin_mapping.keys().isdisjoint(
                        misses[old]
                    ):
                        continue
                    if all(g not in bin_mapping or bin_mapping[g] == v for g, v in mapping.items()):
                        added = {g: v for g, v in mapping.items() if g not in bin_mapping}
                        added_size = size(kind, added)
                        if bin_size + added_size <= _SUBTABLE_PAYLOAD_LIMIT:
                            bin_mapping.update(added)
                            excluded.update(misses[old])
                            bins[bin_no] = (
                                retained_idx,
                                bin_mapping,
                                bin_size + added_size,
                                excluded,
                            )
                            index[old] = retained_idx
                            break
                else:
                    retained_idx = len(retained)
                    retained.append(self.lookups[old])
                    bins.append((retained_idx, mapping, mapping_size, misses[old]))
                    index[old] = retained_idx
        for old, lookup in enumerate(self.lookups):
            if old not in index:
                index[old] = len(retained)
                retained.append(lookup)
        self._remap_lookups(retained, index)

    def prune_lookups(self) -> None:
        """Drop unreachable lookups and share identical nested multiple actions.

        Feature entries retain their distinct indices and execution order. Only
        lookups reached through contextual actions can be canonicalized.
        """
        roots = {i for entries in self.features.values() for i in entries}
        direct = {id(self.lookups[i]) for i in roots}
        reachable = set(roots)
        pending = list(roots)
        while pending:
            lookup = self.lookups[pending.pop()]
            for st in lookup.SubTable:
                for action in getattr(st.ExtSubTable, "SubstLookupRecord", []):
                    if action.LookupListIndex not in reachable:
                        reachable.add(action.LookupListIndex)
                        pending.append(action.LookupListIndex)

        while True:
            retained, index, canonical = [], {}, {}
            for old, lookup in enumerate(self.lookups):
                if old not in reachable:
                    continue
                key = None
                if id(lookup) not in direct and lookup.SubTable:
                    sub = lookup.SubTable[0].ExtSubTable if len(lookup.SubTable) == 1 else None
                    mapping = getattr(sub, "mapping", None)
                    if isinstance(sub, ot.SingleSubst) and mapping is not None:
                        key = (
                            "single",
                            lookup.LookupFlag,
                            getattr(lookup, "MarkFilteringSet", None),
                            tuple(sorted(mapping.items())),
                        )
                    elif isinstance(sub, ot.MultipleSubst) and mapping is not None:
                        key = (
                            "multiple",
                            lookup.LookupFlag,
                            getattr(lookup, "MarkFilteringSet", None),
                            tuple(sorted((g, tuple(seq)) for g, seq in mapping.items())),
                        )
                    elif all(
                        isinstance(st.ExtSubTable, ot.ChainContextSubst)
                        and st.ExtSubTable.Format == 3
                        for st in lookup.SubTable
                    ):
                        key = (
                            "chain",
                            lookup.LookupFlag,
                            getattr(lookup, "MarkFilteringSet", None),
                            tuple(
                                (
                                    tuple(c.glyphs for c in st.ExtSubTable.BacktrackCoverage),
                                    tuple(c.glyphs for c in st.ExtSubTable.InputCoverage),
                                    tuple(c.glyphs for c in st.ExtSubTable.LookAheadCoverage),
                                    tuple(
                                        (a.SequenceIndex, a.LookupListIndex)
                                        for a in st.ExtSubTable.SubstLookupRecord
                                    ),
                                )
                                for st in lookup.SubTable
                            ),
                        )
                if key is not None and key in canonical:
                    index[old] = canonical[key]
                else:
                    index[old] = len(retained)
                    retained.append(lookup)
                    if key is not None:
                        canonical[key] = index[old]
            before = len(self.lookups)
            self._remap_lookups(retained, index)
            if len(retained) == before:
                break
            roots = {i for entries in self.features.values() for i in entries}
            direct = {id(self.lookups[i]) for i in roots}
            reachable = set(roots)
            pending = list(roots)
            while pending:
                lookup = self.lookups[pending.pop()]
                for st in lookup.SubTable:
                    for action in getattr(st.ExtSubTable, "SubstLookupRecord", []):
                        if action.LookupListIndex not in reachable:
                            reachable.add(action.LookupListIndex)
                            pending.append(action.LookupListIndex)

    def _remap_lookups(self, retained: list[Any], index: dict[int, int]) -> None:
        """Update feature and nested references once, including shared replays."""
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

    def _pack_runs(self, subtables: list[Any]) -> list[Any]:
        if len(subtables) < 2:
            return subtables
        packed = self._classes([st.ExtSubTable for st in subtables])
        if packed:
            subtables[0].ExtSubTable = packed
            return subtables[:1]
        mid = len(subtables) // 2
        return self._pack_runs(subtables[:mid]) + self._pack_runs(subtables[mid:])

    def _classes(self, rules: list[Any]) -> Any:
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
        self.prune_lookups()
        self.compact()
        self.prune_lookups()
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
            GlyphClassDef=record(ot.ClassDef, classDefs=dict.fromkeys(self.marks, 3)),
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
