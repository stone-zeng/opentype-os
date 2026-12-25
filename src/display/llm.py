"""Turn one terminal output record into an eight-head TrueType reply."""

from .. import ROOT
from ..font.color import Color
from ..llm.compact import MAX_OUTPUT, CompactDecoder, CompactEncoder
from ..llm.gsub.encoder import install_encoder
from ..llm.truetype.raster import install_decoder

ASSETS = ROOT / "assets/llm"


class LanguageModel:
    states: tuple[str, ...]

    def begin(self, c):
        """Prefix the shell's ordinary byte stream with a private display marker."""
        write = c.action(
            [c.chain([c.pc_all, c.blank], [(1, c.const(c.blank, c.llm_request))])],
            [c.blank],
        )
        return [c.output_guard(), write, c.setreg("f", 1)]

    def scanout(self, video):
        """Consume tagged output only, after clearing, debugging and scheduling."""
        c = video.cpu
        a = c.a
        start = c.g("llmStart", internal=False)
        end = c.g("llmEnd", internal=False)
        owned = {chr(n): c.g(f"llmByte{n}", internal=False) for n in range(32, 127)}
        source = {c.shown[ord(ch)]: name for ch, name in owned.items()}
        previous = [start, *owned.values()]
        c.sub({c.llm_request: start}, tag="rlig")
        # The last record already has a suppressed line break. Preserve that
        # distinction so compact output retains separators between replies.
        finish = c.multi({v: [end, v] for v in (c.lf, c.term)}, tag=None)
        a.add(
            [
                a.rule(source, c.sub(source), back=[previous]),
                a.rule([c.lf, c.term], finish, back=[previous]),
            ]
        )
        self.states = install_encoder(a, owned, CompactEncoder.load(ASSETS))
        c.multi({v: [] for v in (*previous, end)})
        c.g("llmCanvas")
        c.output_colors.update(dict.fromkeys(self.states, Color.TEXT))

    def terminal_data(self, terminal, slot):
        return {g: [slot, terminal.ink(g), *([slot] * (MAX_OUTPUT - 1))] for g in self.states}

    def install(self, font, terminal):
        """The compact glyph advances by 16 cells. Its positioned ink shares the program."""
        install_decoder(font, self.states, CompactDecoder.load(ASSETS))
        for name in self.states:
            font["glyf"][terminal.inks[name]] = font["glyf"][name]
