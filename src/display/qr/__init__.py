"""Stream a shell argument from the input FIFO to the QR display."""

from . import encoding, scanout
from .format import CAPACITY


class QRDisplay:
    def __init__(self, c):
        self.start = c.g("qr.start")
        self.pending = c.g("qr.pending")
        self.cursor = c.g("qr.cursor")
        self.fresh = c.field("qr.fresh", range(32, 127))
        self.payload = c.field("qr.payload", self.fresh)

    def capture(self, video) -> list[int]:
        """Transfer one complete argument, leaving its delimiter for INPUT."""
        c = video.cpu
        pc = c.pc_all
        chars = [c.inp[k] for k in self.fresh]
        # Check length before touching either device. On failure the shell
        # drains the command, or waits for more input if it is incomplete.
        check = c.action(
            [
                c.chain(
                    [pc, c.vals(c.F)],
                    [(1, c.put("f", 1))],
                    ahead=[chars] * n + [c.inp[0]],
                )
                for n in range(1, CAPACITY + 1)
            ]
            + [c.chain([pc, c.vals(c.F)], [(1, c.put("f", 0))])],
            [c.F, c.inp],
        )
        screen = [video.off, video.margin, self.start, video.glyphs.start]
        begin = c.multi({v: [self.pending, self.cursor] for v in screen}, tag=None)
        open_stream = c.action([c.chain([pc, screen], [(1, begin)])], [screen])
        byte = c.field("qr.transfer", self.fresh)
        select = c.action([c.chain([pc, chars], [(1, c.move(c.inp, byte))])], [c.inp])
        consume = c.move(byte, c.used)
        # A single cursor-to-pair substitution per ASCII character would
        # need 95 separate lookup headers. Select the high nibble first,
        # then append the matching low nibble with one of 16 shared maps.
        append = [
            c.multi(
                {
                    byte[k & 0xF0]: [value, self.cursor]
                    for k, value in self.fresh.items()
                    if k & 15 == lo
                },
                tag=None,
            )
            for lo in range(16)
        ]
        take = c.action(
            [
                c.chain(
                    [pc, byte[k], self.cursor],
                    [(1, consume), (2, c.const(self.cursor, byte[k & 0xF0])), (2, append[k & 15])],
                )
                for k in self.fresh
            ],
            [byte, self.cursor],
        )
        # RESET follows the staged bytes and erases only the previous screen.
        finish = c.action(
            [c.chain([pc, self.cursor], [(1, c.const(self.cursor, video.reset))])],
            [self.cursor],
        )
        # Split the growth across two top-level passes. A single contextual
        # application in HarfBuzz stops expanding after 64 glyphs.
        half = CAPACITY // 2
        self.finish = [select, take] * (CAPACITY - half) + [finish]
        commit = c.action(
            [c.apply(pc, [open_stream, *([select, take] * half)], [c.F[1]])],
            [c.F],
        )
        return [check, commit]

    def flush(self, c) -> None:
        c.a.add([c.apply(c.pc_all, self.finish, [self.cursor])], c.vis(c.pc_all, self.cursor))

    def publish(self) -> dict[str, list[str]]:
        return {self.pending: [self.start]} | {v: [self.payload[k]] for k, v in self.fresh.items()}

    def scanout(self, video) -> None:
        c = video.cpu
        data = c.field("qr.code", range(256))
        encoding.pack(c, self.start, self.payload, data)
        encoding.encode(c, data)
        scanout.scanout(video, data, self.start)

    def position(self, font):
        return scanout.position(self, font)
