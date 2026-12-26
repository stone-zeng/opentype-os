"""Stream a shell argument from the input FIFO to the QR display."""

from typing import TYPE_CHECKING, Any

from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.otBase import BaseTable

from src.display.qr import encoding, scanout
from src.display.qr.format import CAPACITY

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine


class QRDisplay:
    def __init__(self, cpu: NativeMachine) -> None:
        self.marks: dict[str, tuple[int, Any]] = {}
        self.bases: dict[str, dict[int, Any]] = {}
        self.start = cpu.g("qr.start")
        self.pending = cpu.g("qr.pending")
        self.cursor = cpu.g("qr.cursor")
        self.fresh = cpu.field("qr.fresh", range(32, 127))
        self.payload = cpu.field("qr.payload", self.fresh)

    def capture(self, video: Framebuffer) -> list[int]:
        """Transfer one complete argument, leaving its delimiter for INPUT."""
        pc = video.cpu.pc_all
        chars = [video.cpu.inp[k] for k in self.fresh]
        # Check length before touching either device. On failure the shell
        # drains the command, or waits for more input if it is incomplete.
        check = video.cpu.action(
            [
                video.cpu.chain(
                    [pc, video.cpu.vals(video.cpu.F)],
                    [(1, video.cpu.put("f", 1))],
                    ahead=[chars] * n + [video.cpu.inp[0]],
                )
                for n in range(1, CAPACITY + 1)
            ]
            + [video.cpu.chain([pc, video.cpu.vals(video.cpu.F)], [(1, video.cpu.put("f", 0))])],
            [video.cpu.F, video.cpu.inp],
        )
        begin = video.cpu.multi({v: [self.pending, self.cursor] for v in video.screen}, tag=None)
        open_stream = video.cpu.action(
            [video.cpu.chain([pc, video.screen], [(1, begin)])], [video.screen]
        )
        byte = video.cpu.field("qr.transfer", self.fresh)
        select = video.cpu.action(
            [video.cpu.chain([pc, chars], [(1, video.cpu.move(video.cpu.inp, byte))])],
            [video.cpu.inp],
        )
        consume = video.cpu.move(byte, video.cpu.used)
        # A single cursor-to-pair substitution per ASCII character would
        # need 95 separate lookup headers. Select the high nibble first,
        # then append the matching low nibble with one of 16 shared maps.
        append = [
            video.cpu.multi(
                {
                    byte[k & 0xF0]: [value, self.cursor]
                    for k, value in self.fresh.items()
                    if k & 15 == lo
                },
                tag=None,
            )
            for lo in range(16)
        ]
        take = video.cpu.action(
            [
                video.cpu.chain(
                    [pc, byte[k], self.cursor],
                    [
                        (1, consume),
                        (2, video.cpu.const(self.cursor, byte[k & 0xF0])),
                        (2, append[k & 15]),
                    ],
                )
                for k in self.fresh
            ],
            [byte, self.cursor],
        )
        # RESET follows the staged bytes and erases only the previous screen.
        finish = video.cpu.action(
            [video.cpu.chain([pc, self.cursor], [(1, video.cpu.const(self.cursor, video.reset))])],
            [self.cursor],
        )
        # Split the growth across two top-level passes. A single contextual
        # application in HarfBuzz stops expanding after 64 glyphs.
        half = CAPACITY // 2
        self.finish = [select, take] * (CAPACITY - half) + [finish]
        commit = video.cpu.action(
            [video.cpu.apply(pc, [open_stream, *([select, take] * half)], [video.cpu.F[1]])],
            [video.cpu.F],
        )
        return [check, commit]

    def flush(self, c: NativeMachine) -> None:
        c.a.add([c.apply(c.pc_all, self.finish, [self.cursor])], c.vis(c.pc_all, self.cursor))

    def publish(self) -> dict[str, list[str]]:
        return {self.pending: [self.start]} | {v: [self.payload[k]] for k, v in self.fresh.items()}

    def scanout(self, video: Framebuffer) -> None:
        data, work = video.transfer[:2]
        encoding.pack(video.cpu, self.start, self.payload, data)
        encoding.encode(video.cpu, data, work)
        scanout.scanout(video, data, self.start)

    def position(self, font: TTFont) -> BaseTable:
        return scanout.position(self, font)
