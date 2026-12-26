"""GSUB rectangle transfers and column-wise DMA bitmap writes."""

from collections.abc import Callable


def transfers(
    video, select_column, insert, fetch
) -> tuple[dict[str, list[int]], Callable[[], None]]:
    """Snapshot a VRAM rectangle or expand a RAM bitmap, then commit the destination."""
    c = video.cpu
    pc, x, t = c.pc_all, c.X_LO, c.reg["t"]
    sy, dx, dy, width = (c.reg[k] for k in c.aux)
    sizes = range(1, 17)
    vals, chain = c.vals, c.chain
    fail = c.apply(pc, [c.const(pc, c.fault)])

    # Validate both extents before any source page is opened. X is wider
    # than a byte, so the first test also rejects X values above 255.
    def fits(register, n):
        return vals(register)[: 257 - n]

    horizontal = c.action(
        [c.apply(pc, [], [c.X_HI[0], fits(x, w), fits(dx, w), width[w]]) for w in sizes] + [fail],
        [c.X_HI, x, dx, width],
    )
    vertical = c.action(
        [c.apply(pc, [], [t[h], fits(sy, h), fits(dy, h)]) for h in sizes] + [fail],
        [t, sy, dy],
    )
    bitmap = c.action(
        [c.apply(pc, [], [c.X_HI[0], fits(x, 8), fits(sy, 8)]), fail], [c.X_HI, x, sy]
    )

    used = c.g("blitUsed")
    source, target = c.g("sourceRows"), c.g("targetRows")

    # HarfBuzz tracks at most 64 input positions per contextual lookup.
    # Mark the two horizontal ranges first, then expand columns and pages
    # in separate passes so that each operation stays within that window.
    columns = [video.column, *video.cols]
    left, right = c.g("blitSrc"), c.g("blitDst")

    def select(reg, marker):
        prefix, index = insert(marker)
        first = select_column(reg, index)
        extend = {
            w: c.table(
                [chain([marker] + [columns] * w, [(i, prefix) for i in range(w, 1, -1)])],
                c.vis(marker, columns),
            )
            for w in sizes
        }
        more = c.action(
            [chain([pc, width[w], marker], [(2, extend[w])]) for w in sizes], [width, marker]
        )
        return first, more, extend[8]

    src, extend_src, eight = select(x, left)
    dst, extend_dst, _ = select(dx, right)
    bitmap_span = c.action([chain([pc, left], [(1, eight)])], [left])
    pending, drawing = c.g("blitPending"), c.g("dmaPending")

    def flush():
        c.a.add(
            [
                c.apply(pc, [src, extend_src, dst, extend_dst], [pending]),
                c.apply(pc, [src, bitmap_span], [drawing]),
            ],
            c.vis(pc, pending, drawing),
        )
        _bitmap_columns(video, left, used)
        c.a.add(
            [c.a.rule(columns, video.open_col, back=[[left, right]])],
            c.vis(left, right, columns),
        )
        # A rectangle at most 16 rows tall touches at most two pages per column.
        # Remove each marker as it is processed so its successor sees the same Y.
        blocks = vals(video.block)
        for marker, reg, rows in ((left, sy, source), (right, dy, target)):
            rules = []
            for j in range(16):
                count = min(j + 2, 16)
                open_pages = c.table(
                    [
                        chain(
                            [marker] + [blocks] * count,
                            [(k, video.open_tile) for k in range(count, j, -1)]
                            + [(0, c.const(marker, rows))],
                        )
                    ],
                    c.vis(marker, blocks),
                )
                rules.append(c.a.rule(marker, open_pages, back=[vals(reg)[16 * j : 16 * j + 16]]))
            c.a.add(rules, c.vis(marker, reg))
        _paint_bitmap(video)
        # DMA uses the same column opening stage, but does not need a copy.
        c.a.add(
            [c.a.rule(source, c.const(source, used), back=[drawing])],
            c.vis(source, drawing, pending),
        )
        done = c.g("blitDone")
        _copy(video, source, target, pending, used, done)
        c.multi(
            {
                pending: [c.IM[ord("L")]],
                drawing: [c.IM[ord("M")]],
                used: [],
                done: [],
                **{g: [] for g in c.vis(*video.transfer)},
            }
        )

    commands = {
        "L": [horizontal, vertical, c.fixed(["im"], [("im", c.const(c.IM, pending))])],
        "M": [
            bitmap,
            fetch,
            video.dma.transpose(),
            c.fixed(["im"], [("im", c.const(c.IM, drawing))]),
        ],
    }
    return commands, flush


def _bitmap_columns(video, marker, used):
    """Move each transposed bitmap byte to its column once, before expansion."""
    c = video.cpu
    columns = video.dma.columns
    # The bitmap bytes are expanded before these cells are used by copying.
    ink = video.scratch[0]
    send = c.move(columns, c.send)
    clear = c.const(marker, c.empty)
    store = c.move(c.receive, ink)
    steps = []
    for i in range(8):
        steps.extend(
            [
                (8 + i, clear),
                (i, send),
                (i, c.write_link),
                (i, c.const(c.send, video.dma.scratch if i == 0 else used)),
                (8 + i, store),
            ]
        )
    c.a.add(
        [c.chain([c.vals(columns)] * 8 + [marker] * 8, steps)],
        c.vis(columns, marker),
    )
    c.multi(
        {
            v: [c.empty, *[video.dma.bits[n >> i & 1] for i in reversed(range(8))], marker]
            for n, v in ink.items()
        }
    )


def _paint_bitmap(video):
    """Mark the eight pixels at Y in each opened column and paint them locally."""
    c = video.cpu
    y, row = c.reg["aux0"], c.receive
    c.a.add(
        [c.a.rule(c.empty, c.const(c.empty, row[n]), back=[y[n]]) for n in range(249)],
        c.vis(y, c.empty),
    )
    # A mark filter skips page headers when the run crosses a page boundary.
    segment = c.field("dmaSegment", range(16))
    target = c.g("dmaTarget")
    mark = c.const(video.mem, target)
    select = c.table(
        [
            c.chain(
                [segment[i]] + [c.vals(video.mem)] * (i + 8), [(i + k + 1, mark) for k in range(8)]
            )
            for i in segment
        ],
        c.vis(segment, video.mem),
    )
    rules = []
    for n in range(249):
        j, i = divmod(n, 16)
        rules.append(
            c.chain(
                [row[n]] + [c.vals(video.block)] * (j + 1),
                [
                    (j + 1, c.const(video.block, segment[i])),
                    (j + 1, select),
                    (j + 1, c.const(segment, video.block[j])),
                ],
            )
        )
    c.a.add(rules, c.vis(row, video.block))
    bits = video.dma.bits
    cells = c.vis(bits, target)
    # The matching pixel stays eight slots to the right of its bit until
    # that bit is copied, provided we work from bottom to top.
    write = c.table(
        [
            c.chain([v] + [cells] * 7 + [target], [(8, c.const(target, video.mem[i * 255]))])
            for i, v in bits.items()
        ],
        cells,
    )
    c.a.add(
        [c.chain([c.vals(bits)] * 8, [(i, write) for i in reversed(range(8))])],
        c.vals(bits),
    )
    c.multi({v: [] for v in c.vis(bits, row)})


def _copy(video, source, target, pending, used, done):
    """Copy the selected rows, retaining source values through overlapping writes."""
    c = video.cpu
    vals, vis, chain = c.vals, c.vis, c.chain
    mem = video.mem
    src = video.transfer
    # Copy markers are consumed before framebuffer painting reuses these cells.
    byte, top = video.scratch
    dest, first = c.g("blitTarget"), c.g("blitFirst")
    segment = c.field("blitSegment", range(16))
    # These temporary fields are cleared during row selection and painting,
    # before the same glyphs become the first two active transfer lanes.
    head, row = src[:2]
    # Find the first byte in each source or destination column. The run
    # can straddle two pages, so count pixels independently of page headers.
    mark = c.move(mem, head)
    locate = c.table(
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
                    (0, c.const(row, used)),
                    (j + 1, c.const(video.block, segment[i])),
                    (j + 1, locate),
                    (j + 1, c.const(segment, video.block[j])),
                ],
            )
        )
    locate_rows = c.table(start, vis(row, video.block))
    height = c.reg["t"]
    for tag, reg, single, rest in (
        (source, c.reg["aux0"], c.move(head, top), c.move(mem, byte)),
        (target, c.reg["aux2"], c.const(head, first), c.const(mem, dest)),
    ):
        c.a.add(
            [
                chain([tag], [(0, c.const(tag, row[n])), (0, locate_rows)], back=[reg[n]])
                for n in row
            ],
            vis(tag, reg),
        )
        lengths = []
        for h in range(1, 17):
            paint = c.table(
                [
                    chain(
                        [vals(head)] + [vals(mem)] * (h - 1),
                        [(0, single)] + [(i, rest) for i in range(1, h)],
                    )
                ],
                vis(head, mem),
            )
            lengths.append(c.a.rule(vals(head), paint, back=[height[h]]))
        c.a.add(lengths, vis(head, height))
        if tag == source:
            # Snapshot each byte alongside the unchanged original.
            c.multi({v: [v, mem[n]] for group in (top, byte) for n, v in group.items()})

    # Each pass pairs one source column with one destination column. Use
    # one mark filter per row to copy in either direction without moving
    # the lookup cursor back and forth between distant pixel addresses.
    dst = [c.g(f"paste{i}") for i in range(16)]
    activate = []
    for initial, other, active, take in (
        (
            vals(top),
            vals(byte),
            vals(src[0]),
            [c.move(top if i == 0 else byte, field) for i, field in enumerate(src)],
        ),
    ):
        grab = c.table(
            [
                chain([initial] + [other] * (h - 1), list(enumerate(take[:h])))
                for h in range(16, 0, -1)
            ],
            vis(initial, other),
        )
        activate.append(
            c.table([c.a.rule(initial, grab, back=[pending])], vis(initial, active, pending))
        )
    copy = []
    for cell, field in zip(dst, src, strict=True):
        copy.append(
            c.table(
                [c.a.rule(cell, c.const(cell, mem[i]), back=[v]) for i, v in field.items()]
                + [c.a.rule(cell, c.const(cell, mem[i]), ahead=[v]) for i, v in field.items()],
                vis(cell, field),
            )
        )
    copy_col = c.table(
        [
            chain([dst[i] for i in range(h)], [(i, copy[i]) for i in range(h)])
            for h in range(16, 0, -1)
        ],
        dst,
    )
    # Source columns are visited left to right. Retire the previous column
    # at its first lane before activating the next one. Only that lane can
    # trigger cleanup, so a newly activated column survives the same pass.
    clear = c.const(vis(*src), used)
    retire = c.table(
        [
            chain([vals(field) for field in src[:h]], [(i, clear) for i in range(h)])
            for h in range(len(src), 0, -1)
        ],
        vis(*src),
    )
    grab_dst_only = c.table(
        [
            chain(
                [first] + [dest] * (h - 1),
                [(0, c.const(first, dst[0]))] + [(i, c.const(dest, dst[i])) for i in range(1, h)],
            )
            for h in range(16, 0, -1)
        ],
        vis(first, dest),
    )
    prepend_done = c.multi({v: [done, v] for v in mem.values()}, tag=None)
    grab_dst_now = c.table(
        [
            chain(
                [first] + [dest] * (h - 1),
                [(0, c.const(first, dst[0]))]
                + [(i, c.const(dest, dst[i])) for i in range(1, h)]
                + [(i, copy[i]) for i in range(h)]
                + [(0, prepend_done)],
            )
            for h in range(16, 0, -1)
        ],
        vis(first, dest),
    )
    activate_dst = c.table(
        [
            c.a.rule(first, grab_dst_now, back=[vals(head), pending]),
            c.a.rule(first, grab_dst_only, back=[pending]),
        ],
        vis(first, dst[0], done, pending, head),
    )
    clear_done = c.multi({done: []}, tag=None)
    begin = len(c.a.features["rlig"])
    c.a.add(
        [
            c.apply(vals(head), [retire]),
            c.apply(vals(top), [activate[0]]),
            c.apply(done, [clear_done]),
            c.apply(first, [activate_dst]),
            c.apply(dst[0], [copy_col]),
            *[c.apply(cell, [op]) for cell, op in zip(dst, copy, strict=True)],
        ],
        vis(head, top, done, first, dst[0]),
    )
    c.a.repeat(begin, len(c.a.features["rlig"]), 16)
