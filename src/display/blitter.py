"""GSUB rectangle transfers and column-wise DMA bitmap writes."""

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native.core import GlyphField


def transfers(
    video: Framebuffer,
    select_column: Callable[[GlyphField, int], int],
    insert: Callable[[str], tuple[int, int]],
    fetch: int,
) -> tuple[dict[str, list[int]], Callable[[], None]]:
    """Snapshot a VRAM rectangle or expand a RAM bitmap, then commit the destination."""
    pc, x, t = video.cpu.pc_all, video.cpu.X_LO, video.cpu.reg["t"]
    sy, dx, dy, width = (video.cpu.reg[k] for k in video.cpu.aux)
    sizes = range(1, 17)
    vals, chain = video.cpu.vals, video.cpu.chain
    fail = video.cpu.apply(pc, [video.cpu.const(pc, video.cpu.fault)])

    # Validate both extents before any source page is opened. X is wider
    # than a byte, so the first test also rejects X values above 255.
    def fits(register: GlyphField, n: int) -> tuple[str, ...]:
        return vals(register)[: 257 - n]

    horizontal = video.cpu.action(
        [
            video.cpu.apply(pc, [], [video.cpu.X_HI[0], fits(x, w), fits(dx, w), width[w]])
            for w in sizes
        ]
        + [fail],
        [video.cpu.X_HI, x, dx, width],
    )
    vertical = video.cpu.action(
        [video.cpu.apply(pc, [], [t[h], fits(sy, h), fits(dy, h)]) for h in sizes] + [fail],
        [t, sy, dy],
    )
    bitmap = video.cpu.action(
        [video.cpu.apply(pc, [], [video.cpu.X_HI[0], fits(x, 8), fits(sy, 8)]), fail],
        [video.cpu.X_HI, x, sy],
    )

    used = video.cpu.g("blitUsed")
    source, target = video.cpu.g("sourceRows"), video.cpu.g("targetRows")

    # HarfBuzz tracks at most 64 input positions per contextual lookup.
    # Mark the two horizontal ranges first, then expand columns and pages
    # in separate passes so that each operation stays within that window.
    columns = [video.column, *video.cols]
    left, right = video.cpu.g("blitSrc"), video.cpu.g("blitDst")

    def select(reg: GlyphField, marker: str) -> tuple[int, int, int]:
        prefix, index = insert(marker)
        first = select_column(reg, index)
        extend = {
            w: video.cpu.table(
                [chain([marker] + [columns] * w, [(i, prefix) for i in range(w, 1, -1)])],
                video.cpu.vis(marker, columns),
            )
            for w in sizes
        }
        more = video.cpu.action(
            [chain([pc, width[w], marker], [(2, extend[w])]) for w in sizes], [width, marker]
        )
        return first, more, extend[8]

    src, extend_src, eight = select(x, left)
    dst, extend_dst, _ = select(dx, right)
    bitmap_span = video.cpu.action([chain([pc, left], [(1, eight)])], [left])
    pending, drawing = video.cpu.g("blitPending"), video.cpu.g("dmaPending")

    def flush() -> None:
        video.cpu.a.add(
            [
                video.cpu.apply(pc, [src, extend_src, dst, extend_dst], [pending]),
                video.cpu.apply(pc, [src, bitmap_span], [drawing]),
            ],
            video.cpu.vis(pc, pending, drawing),
        )
        _bitmap_columns(video, left, used)
        video.cpu.a.add(
            [video.cpu.a.rule(columns, video.open_col, back=[[left, right]])],
            video.cpu.vis(left, right, columns),
        )
        # A rectangle at most 16 rows tall touches at most two pages per column.
        # Remove each marker as it is processed so its successor sees the same Y.
        blocks = vals(video.block)
        for marker, reg, rows in ((left, sy, source), (right, dy, target)):
            rules = []
            for j in range(16):
                count = min(j + 2, 16)
                open_pages = video.cpu.table(
                    [
                        chain(
                            [marker] + [blocks] * count,
                            [(k, video.open_tile) for k in range(count, j, -1)]
                            + [(0, video.cpu.const(marker, rows))],
                        )
                    ],
                    video.cpu.vis(marker, blocks),
                )
                rules.append(
                    video.cpu.a.rule(marker, open_pages, back=[vals(reg)[16 * j : 16 * j + 16]])
                )
            video.cpu.a.add(rules, video.cpu.vis(marker, reg))
        _paint_bitmap(video)
        # DMA uses the same column opening stage, but does not need a copy.
        video.cpu.a.add(
            [video.cpu.a.rule(source, video.cpu.const(source, used), back=[drawing])],
            video.cpu.vis(source, drawing, pending),
        )
        done = video.cpu.g("blitDone")
        _copy(video, source, target, pending, used, done)
        video.cpu.multi(
            {
                pending: [video.cpu.IM[ord("L")]],
                drawing: [video.cpu.IM[ord("M")]],
                used: [],
                done: [],
                **{g: [] for g in video.cpu.vis(*video.transfer)},
            }
        )

    commands = {
        "L": [
            horizontal,
            vertical,
            video.cpu.fixed(["im"], [("im", video.cpu.const(video.cpu.IM, pending))]),
        ],
        "M": [
            bitmap,
            fetch,
            video.dma.transpose(),
            video.cpu.fixed(["im"], [("im", video.cpu.const(video.cpu.IM, drawing))]),
        ],
    }
    return commands, flush


def _bitmap_columns(video: Framebuffer, marker: str, used: str) -> None:
    """Move each transposed bitmap byte to its column once, before expansion."""
    columns = video.dma.columns
    # The bitmap bytes are expanded before these cells are used by copying.
    ink = video.scratch[0]
    send = video.cpu.move(columns, video.cpu.send)
    clear = video.cpu.const(marker, video.cpu.empty)
    store = video.cpu.move(video.cpu.receive, ink)
    steps = []
    for i in range(8):
        steps.extend(
            [
                (8 + i, clear),
                (i, send),
                (i, video.cpu.write_link),
                (i, video.cpu.const(video.cpu.send, video.dma.scratch if i == 0 else used)),
                (8 + i, store),
            ]
        )
    video.cpu.a.add(
        [video.cpu.chain([video.cpu.vals(columns)] * 8 + [marker] * 8, steps)],
        video.cpu.vis(columns, marker),
    )
    video.cpu.multi(
        {
            v: [video.cpu.empty, *[video.dma.bits[n >> i & 1] for i in reversed(range(8))], marker]
            for n, v in ink.items()
        }
    )


def _paint_bitmap(video: Framebuffer) -> None:
    """Mark the eight pixels at Y in each opened column and paint them locally."""
    y, row = video.cpu.reg["aux0"], video.cpu.receive
    video.cpu.a.add(
        [
            video.cpu.a.rule(video.cpu.empty, video.cpu.const(video.cpu.empty, row[n]), back=[y[n]])
            for n in range(249)
        ],
        video.cpu.vis(y, video.cpu.empty),
    )
    # A mark filter skips page headers when the run crosses a page boundary.
    segment = video.cpu.field("dmaSegment", range(16))
    target = video.cpu.g("dmaTarget")
    mark = video.cpu.const(video.mem, target)
    select = video.cpu.table(
        [
            video.cpu.chain(
                [segment[i]] + [video.cpu.vals(video.mem)] * (i + 8),
                [(i + k + 1, mark) for k in range(8)],
            )
            for i in segment
        ],
        video.cpu.vis(segment, video.mem),
    )
    rules = []
    for n in range(249):
        j, i = divmod(n, 16)
        rules.append(
            video.cpu.chain(
                [row[n]] + [video.cpu.vals(video.block)] * (j + 1),
                [
                    (j + 1, video.cpu.const(video.block, segment[i])),
                    (j + 1, select),
                    (j + 1, video.cpu.const(segment, video.block[j])),
                ],
            )
        )
    video.cpu.a.add(rules, video.cpu.vis(row, video.block))
    bits = video.dma.bits
    cells = video.cpu.vis(bits, target)
    # The matching pixel stays eight slots to the right of its bit until
    # that bit is copied, provided we work from bottom to top.
    write = video.cpu.table(
        [
            video.cpu.chain(
                [v] + [cells] * 7 + [target], [(8, video.cpu.const(target, video.mem[i * 255]))]
            )
            for i, v in bits.items()
        ],
        cells,
    )
    video.cpu.a.add(
        [video.cpu.chain([video.cpu.vals(bits)] * 8, [(i, write) for i in reversed(range(8))])],
        video.cpu.vals(bits),
    )
    video.cpu.multi({v: [] for v in video.cpu.vis(bits, row)})


def _copy(video: Framebuffer, source: str, target: str, pending: str, used: str, done: str) -> None:
    """Copy the selected rows, retaining source values through overlapping writes."""
    vals, vis, chain = video.cpu.vals, video.cpu.vis, video.cpu.chain
    mem = video.mem
    src = video.transfer
    # Copy markers are consumed before framebuffer painting reuses these cells.
    byte, top = video.scratch
    dest, first = video.cpu.g("blitTarget"), video.cpu.g("blitFirst")
    segment = video.cpu.field("blitSegment", range(16))
    # These temporary fields are cleared during row selection and painting,
    # before the same glyphs become the first two active transfer lanes.
    head, row = src[:2]
    # Find the first byte in each source or destination column. The run
    # can straddle two pages, so count pixels independently of page headers.
    mark = video.cpu.move(mem, head)
    locate = video.cpu.table(
        [chain([segment[i]] + [vals(mem)] * (i + 1), [(i + 1, mark)]) for i in segment],
        vis(segment, mem),
    )
    start = []
    for n in row:
        j, i = divmod(n, 16)
        start.append(
            chain(
                [row[n]] + [vals(video.block)] * (j + 1),
                [
                    (0, video.cpu.const(row, used)),
                    (j + 1, video.cpu.const(video.block, segment[i])),
                    (j + 1, locate),
                    (j + 1, video.cpu.const(segment, video.block[j])),
                ],
            )
        )
    locate_rows = video.cpu.table(start, vis(row, video.block))
    height = video.cpu.reg["t"]
    for tag, reg, single, rest in (
        (source, video.cpu.reg["aux0"], video.cpu.move(head, top), video.cpu.move(mem, byte)),
        (target, video.cpu.reg["aux2"], video.cpu.const(head, first), video.cpu.const(mem, dest)),
    ):
        video.cpu.a.add(
            [
                chain([tag], [(0, video.cpu.const(tag, row[n])), (0, locate_rows)], back=[reg[n]])
                for n in row
            ],
            vis(tag, reg),
        )
        lengths = []
        for h in range(1, 17):
            paint = video.cpu.table(
                [
                    chain(
                        [vals(head)] + [vals(mem)] * (h - 1),
                        [(0, single)] + [(i, rest) for i in range(1, h)],
                    )
                ],
                vis(head, mem),
            )
            lengths.append(video.cpu.a.rule(vals(head), paint, back=[height[h]]))
        video.cpu.a.add(lengths, vis(head, height))
        if tag == source:
            # Snapshot each byte alongside the unchanged original.
            video.cpu.multi({v: [v, mem[n]] for group in (top, byte) for n, v in group.items()})

    # Each pass pairs one source column with one destination column. Use
    # one mark filter per row to copy in either direction without moving
    # the lookup cursor back and forth between distant pixel addresses.
    dst = [video.cpu.g(f"paste{i}") for i in range(16)]
    activate = []
    for initial, other, active, take in (
        (
            vals(top),
            vals(byte),
            vals(src[0]),
            [video.cpu.move(top if i == 0 else byte, field) for i, field in enumerate(src)],
        ),
    ):
        grab = video.cpu.table(
            [
                chain([initial] + [other] * (h - 1), list(enumerate(take[:h])))
                for h in range(16, 0, -1)
            ],
            vis(initial, other),
        )
        activate.append(
            video.cpu.table(
                [video.cpu.a.rule(initial, grab, back=[pending])], vis(initial, active, pending)
            )
        )
    copy = []
    for cell, field in zip(dst, src, strict=True):
        copy.append(
            video.cpu.table(
                [
                    video.cpu.a.rule(cell, video.cpu.const(cell, mem[i]), back=[v])
                    for i, v in field.items()
                ]
                + [
                    video.cpu.a.rule(cell, video.cpu.const(cell, mem[i]), ahead=[v])
                    for i, v in field.items()
                ],
                vis(cell, field),
            )
        )
    copy_col = video.cpu.table(
        [
            chain([dst[i] for i in range(h)], [(i, copy[i]) for i in range(h)])
            for h in range(16, 0, -1)
        ],
        dst,
    )
    # Source columns are visited left to right. Retire the previous column
    # at its first lane before activating the next one. Only that lane can
    # trigger cleanup, so a newly activated column survives the same pass.
    clear = video.cpu.const(vis(*src), used)
    retire = video.cpu.table(
        [
            chain([vals(field) for field in src[:h]], [(i, clear) for i in range(h)])
            for h in range(len(src), 0, -1)
        ],
        vis(*src),
    )
    grab_dst_only = video.cpu.table(
        [
            chain(
                [first] + [dest] * (h - 1),
                [(0, video.cpu.const(first, dst[0]))]
                + [(i, video.cpu.const(dest, dst[i])) for i in range(1, h)],
            )
            for h in range(16, 0, -1)
        ],
        vis(first, dest),
    )
    prepend_done = video.cpu.multi({v: [done, v] for v in mem.values()}, tag=None)
    grab_dst_now = video.cpu.table(
        [
            chain(
                [first] + [dest] * (h - 1),
                [(0, video.cpu.const(first, dst[0]))]
                + [(i, video.cpu.const(dest, dst[i])) for i in range(1, h)]
                + [(i, copy[i]) for i in range(h)]
                + [(0, prepend_done)],
            )
            for h in range(16, 0, -1)
        ],
        vis(first, dest),
    )
    activate_dst = video.cpu.table(
        [
            video.cpu.a.rule(first, grab_dst_now, back=[vals(head), pending]),
            video.cpu.a.rule(first, grab_dst_only, back=[pending]),
        ],
        vis(first, dst[0], done, pending, head),
    )
    clear_done = video.cpu.multi({done: []}, tag=None)
    begin = len(video.cpu.a.features["rlig"])
    video.cpu.a.add(
        [
            video.cpu.apply(vals(head), [retire]),
            video.cpu.apply(vals(top), [activate[0]]),
            video.cpu.apply(done, [clear_done]),
            video.cpu.apply(first, [activate_dst]),
            video.cpu.apply(dst[0], [copy_col]),
            *[video.cpu.apply(cell, [op]) for cell, op in zip(dst, copy, strict=True)],
        ],
        vis(head, top, done, first, dst[0]),
    )
    video.cpu.a.repeat(begin, len(video.cpu.a.features["rlig"]), 16)
