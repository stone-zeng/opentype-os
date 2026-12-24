"""Select and replace a game screen from the shell's mixed seed bytes."""

from .bow import Bow
from .radar import METER_COLORS, Radar


class Games:
    colors = METER_COLORS

    def __init__(self, cpu):
        self.radar = Radar(cpu)
        self.bow = Bow(cpu)
        self.starts = (*self.radar.starts, *self.bow.starts)
        self.storage = (*self.starts, *self.bow.heights)

    def instructions(self, video) -> dict[str, list[int]]:
        c, screen = video.cpu, video.screen
        pc, chain = c.pc_all, c.chain

        def launch(*coordinates) -> list[int]:
            # Stage all coordinates ahead of RESET so replacing a previous
            # game removes its entire payload, including the old ring.
            pending = [c.g(f"game.pending{i}") for i in range(len(coordinates))]
            game_screen = c.multi({v: [*pending, video.reset] for v in screen}, tag=None)
            steps = [c.action([chain([pc, screen], [(1, game_screen)])], [screen])]
            for marker, (source, choices, select) in zip(pending, coordinates, strict=True):
                steps.append(
                    c.action(
                        [
                            chain(
                                [pc, [v for n, v in source.items() if select(n) == i], marker],
                                [(2, c.const(marker, choice))],
                            )
                            for i, choice in enumerate(choices)
                        ],
                        [source, marker],
                    )
                )
            return steps

        return {
            "b": launch((c.A, self.radar.starts, lambda n: n % len(self.radar.starts))),
            "q": launch(
                (c.A, self.bow.starts, self.bow.fold),
                (c.reg["z"], self.bow.heights, self.bow.fold),
            ),
        }

    def scanout(self, video) -> None:
        self.radar.scanout(video)
        self.bow.scanout(video)
        self.variations = self.radar.variations | self.bow.variations
