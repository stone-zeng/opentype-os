"""Route validated shell requests through the GSUB language model."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.machine.native import NativeMachine

from src import ROOT

ASSETS = ROOT / "assets/llm"


class LanguageModel:
    def __init__(self, cpu: NativeMachine, *, enabled: bool = False) -> None:
        self.cpu = cpu
        self.enabled = enabled

    def begin(self) -> list[int]:
        """Mark output only for the shell's validated LLM request."""
        if not self.enabled:
            return [self.cpu.setreg("f", 0)]
        write = self.cpu.action(
            [
                self.cpu.chain(
                    [self.cpu.pc_all, self.cpu.blank],
                    [(1, self.cpu.const(self.cpu.blank, self.cpu.llm_request))],
                )
            ],
            [self.cpu.blank],
        )
        return [self.cpu.output_guard(), write, self.cpu.setreg("f", 1)]

    def scanout(self, padding: str) -> dict[int, str]:
        """Replace each completed request with its reply and reserved cells."""
        if not self.enabled:
            return {}

        import numpy as np

        from src.llm import tokenizer
        from src.llm.compact import MAX_OUTPUT, CompactDecoder, CompactEncoder
        from src.llm.gsub.decoder import install_generator
        from src.llm.gsub.encoder import install_encoder

        start = self.cpu.g("llmStart", internal=False)
        end = self.cpu.g("llmEnd", internal=False)
        owned = {chr(n): self.cpu.g(f"llmByte{n}", internal=False) for n in range(32, 127)}
        source = {self.cpu.shown[ord(ch)]: name for ch, name in owned.items()}
        previous = [start, *owned.values()]
        self.cpu.sub({self.cpu.llm_request: start}, tag="rlig")
        finish = self.cpu.multi({v: [end, v] for v in (self.cpu.lf, self.cpu.term)}, tag=None)
        self.cpu.a.add(
            [
                self.cpu.a.rule(source, self.cpu.sub(source), back=[previous]),
                self.cpu.a.rule([self.cpu.lf, self.cpu.term], finish, back=[previous]),
            ]
        )
        with np.load(ASSETS / "encoder.npz", allow_pickle=False) as data:
            version = int(data["version"].item())
        if version == 3:
            from src.llm.gsub.decoder_v3 import install_v3_generator
            from src.llm.gsub.encoder_v3 import install_bigram_encoder
            from src.llm.v3 import BigramEncoder, BilinearSubwordDecoder

            bits = install_bigram_encoder(
                self.cpu.a, owned, BigramEncoder.load(ASSETS), consume=True
            )
            program = install_v3_generator(
                self.cpu.a, BilinearSubwordDecoder.load(ASSETS), bits=bits
            )
            max_output = 16
        else:
            trits = install_encoder(self.cpu.a, owned, CompactEncoder.load(ASSETS), consume=True)
            program = install_generator(self.cpu.a, CompactDecoder.load(ASSETS), trits=trits)
            max_output = MAX_OUTPUT
        outputs = tuple(program.output.values())
        self.cpu.a.add(
            [
                self.cpu.a.rule(
                    end,
                    self.cpu.multi({end: [padding] * (max_output - length)}, tag=None),
                    back=[outputs] * length + [start],
                )
                for length in range(max_output)
            ],
            self.cpu.vis(start, outputs, end),
        )
        self.cpu.multi({g: [] for g in (start, end, *owned.values())})
        if version == 3:
            return program.output
        return {ord(tokenizer.decode([token])): glyph for token, glyph in program.output.items()}
