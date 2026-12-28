"""Reserve one terminal cell for a validated glyph and its recognition result."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.display.bitmap.dma import BitmapDMA
    from src.machine.native import NativeMachine


class DigitReader:
    def __init__(self, cpu: NativeMachine, dma: BitmapDMA) -> None:
        self.cpu = cpu
        self.dma = dma

    def begin(self) -> list[int]:
        """Snapshot RAM[Y] in one transfer, including the current V header level."""
        c, color = self.cpu, self.dma.color
        work, pending = color.work, color.pending
        # The shell enters from dump with a validated file at 0 or draft at 2.
        # A byte-at-a-time dump would spend 29 output cells per color digit
        # and can exhaust the shaper's operation budget on repeated requests.
        tag = c.move(c.ram, work)
        select = []
        for size in (29, 16):
            reserve = c.multi({c.blank: [c.ocr_request, *([pending] * size)]}, tag=None)
            grow = c.action([c.chain([c.pc_all, c.blank], [(1, reserve)])], [c.blank])
            for y in (0, 2):
                source = [c.vals(c.ram)] * (y + size)
                if size == 29:
                    source[y] = c.ram[ord("!")]
                select.append(
                    c.chain(
                        [c.pc_all, c.Y[y], *source],
                        [(2 + y + i, tag) for i in range(size)] + [(0, grow)],
                    )
                )
        prepare = c.action(select, [c.Y, c.ram])

        # Both processes can run the shell. The second RAM is after the
        # terminal, so support each direction just like inline typesetting.
        mono = []
        for before in (True, False):
            source, dest = [c.vals(work)] * 16, [pending] * 16
            fields = source + dest if before else dest + source
            src, dst = (1, 17) if before else (17, 1)
            steps = color.plane(src, dst, 0, pending, c.shown, c.ram, stop=16)
            mono.append(c.chain([c.pc_all, *fields], steps))
        copy = c.action(
            [
                c.apply(c.pc_all, [color.copy(c.shown), color.restore_ram], [work[ord("!")]]),
                c.apply(c.pc_all, [c.action(mono, [work, pending])]),
            ],
            [work],
        )
        return [c.output_guard(), prepare, copy]

    def scanout(self) -> None:
        from src.ocr.gsub import install
        from src.ocr.model import DigitModel

        c = self.cpu
        install(
            c.a,
            DigitModel.load(),
            c.shared_scratch_lanes(),
            c.ocr_request,
            c.shown,
            c.shown_roles["number"],
        )
