"""Select and replace a game screen from the shell's mixed seed bytes."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from src.display.games.bow import Bow
from src.display.games.radar import METER_COLORS, Radar

if TYPE_CHECKING:
    from src.display.framebuffer import Framebuffer
    from src.machine.native import NativeMachine


class Games:
    colors = METER_COLORS

    def __init__(self, cpu: NativeMachine) -> None:
        self.radar = Radar(cpu)
        self.bow = Bow(cpu)
        self.starts = (*self.radar.starts, *self.bow.starts)
        self.storage = (*self.starts, *self.bow.heights)

    def instructions(self, video: Framebuffer) -> dict[str, list[int]]:
        pc, chain = video.cpu.pc_all, video.cpu.chain

        def launch(
            *coordinates: tuple[dict[int, str], tuple[str, ...], Callable[[int], int]],
        ) -> list[int]:
            # Stage all coordinates ahead of RESET so replacing a previous
            # game removes its entire payload, including the old ring.
            pending = [video.cpu.g(f"game.pending{i}") for i in range(len(coordinates))]
            game_screen = video.cpu.multi(
                {v: [*pending, video.reset] for v in video.screen}, tag=None
            )
            steps = [
                video.cpu.action([chain([pc, video.screen], [(1, game_screen)])], [video.screen])
            ]
            for marker, (source, choices, select) in zip(pending, coordinates, strict=True):
                steps.append(
                    video.cpu.action(
                        [
                            chain(
                                [pc, [v for n, v in source.items() if select(n) == i], marker],
                                [(2, video.cpu.const(marker, choice))],
                            )
                            for i, choice in enumerate(choices)
                        ],
                        [source, marker],
                    )
                )
            return steps

        return {
            "b": launch((video.cpu.A, self.radar.starts, lambda n: n % len(self.radar.starts))),
            "q": launch(
                (video.cpu.A, self.bow.starts, self.bow.fold),
                (video.cpu.reg["z"], self.bow.heights, self.bow.fold),
            ),
        }

    def scanout(self, video: Framebuffer) -> None:
        self.radar.scanout(video)
        self.bow.scanout(video)
        self.variations = self.radar.variations | self.bow.variations
