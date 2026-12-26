"""Route validated shell requests through the GSUB language model."""

from types import ModuleType

from .. import ROOT

ASSETS = ROOT / "assets/llm"


class LanguageModel:
    def __init__(self, cpu: ModuleType, *, enabled: bool = False) -> None:
        self.cpu = cpu
        self.enabled = enabled

    def begin(self) -> list[int]:
        """Mark output only for the shell's validated LLM request."""
        c = self.cpu
        if not self.enabled:
            return [c.setreg("f", 0)]
        write = c.action(
            [c.chain([c.pc_all, c.blank], [(1, c.const(c.blank, c.llm_request))])],
            [c.blank],
        )
        return [c.output_guard(), write, c.setreg("f", 1)]

    def scanout(self, padding: str) -> dict[int, str]:
        """Replace each completed request with its reply and reserved cells."""
        if not self.enabled:
            return {}

        from ..llm import tokenizer
        from ..llm.compact import MAX_OUTPUT, CompactDecoder, CompactEncoder
        from ..llm.gsub.decoder import install_generator
        from ..llm.gsub.encoder import install_encoder

        c = self.cpu
        a = c.a
        start = c.g("llmStart", internal=False)
        end = c.g("llmEnd", internal=False)
        owned = {chr(n): c.g(f"llmByte{n}", internal=False) for n in range(32, 127)}
        source = {c.shown[ord(ch)]: name for ch, name in owned.items()}
        previous = [start, *owned.values()]
        c.sub({c.llm_request: start}, tag="rlig")
        finish = c.multi({v: [end, v] for v in (c.lf, c.term)}, tag=None)
        a.add(
            [
                a.rule(source, c.sub(source), back=[previous]),
                a.rule([c.lf, c.term], finish, back=[previous]),
            ]
        )
        trits = install_encoder(a, owned, CompactEncoder.load(ASSETS), consume=True)
        program = install_generator(a, CompactDecoder.load(ASSETS), trits=trits)
        outputs = tuple(program.output.values())
        a.add(
            [
                a.rule(
                    end,
                    c.multi({end: [padding] * (MAX_OUTPUT - length)}, tag=None),
                    back=[outputs] * length + [start],
                )
                for length in range(MAX_OUTPUT)
            ],
            c.vis(start, outputs, end),
        )
        c.multi({g: [] for g in (start, end, *owned.values())})
        return {ord(tokenizer.decode([token])): glyph for token, glyph in program.output.items()}
