"""A bounded, stack-checked subset of TrueType bytecode for font functions."""

from contextlib import contextmanager
from itertools import batched
from struct import pack

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.ttProgram import Program, instructions

# Only fixed-arity instructions can use fontTools' stack effects directly.
_FIXED = (
    {"ADD", "SUB", "MUL", "DIV", "ABS", "NEG", "MIN", "MAX", "FLOOR"}
    | {"EQ", "NEQ", "LT", "LTEQ", "GT", "GTEQ", "AND", "OR", "NOT"}
    | {"DUP", "ROLL", "SWAP", "POP", "RS", "WS", "IF", "ELSE", "EIF"}
    | {"SVTCA", "MPPEM", "GC", "SCFS"}
)
_OPS = {
    name: (opcode, pops, pushes)
    for opcode, name, _, _, pops, pushes in instructions
    if name in _FIXED
}


class Function:
    """A forward-only FDEF body. All integer operands are raw TrueType stack units."""

    def __init__(self, program, index, inputs, outputs):
        self.program = program
        self.index = index
        self.inputs = self.depth = self.peak = inputs
        self.outputs = outputs
        self.code = bytearray()
        self.operations = 0
        self.branches = []
        self.jumps = {}
        self.labels = set()

    def _effect(self, pop, push):
        if self.index < len(self.program.functions):
            raise ValueError("function is already closed")
        if self.depth < pop:
            raise ValueError("TrueType stack underflow")
        self.depth += push - pop
        self.peak = max(self.peak, self.depth)
        if self.peak > 65535:
            raise ValueError("TrueType stack exceeds maxp capacity")
        self.operations += 1

    def push(self, *values: int):
        """Emit a byte or signed word push. Build upper Storage addresses with ADD."""
        for group in batched(values, 255):
            if any(type(v) is not int or not -32768 <= v <= 65534 for v in group):
                raise ValueError("unsupported TrueType constant")
            if max(group) > 32767:
                for v in group:
                    if v > 32767:
                        self.push(32767, v - 32767).op("ADD")
                    else:
                        self.push(v)
                continue
            words = min(group) < 0 or max(group) > 255
            count = len(group)
            self._effect(0, count)
            if count <= 8:
                self.code.append((0xB8 if words else 0xB0) + count - 1)
            else:
                self.code.extend((0x41 if words else 0x40, count))
            self.code.extend(pack(f">{count}h", *group) if words else bytes(group))
        return self

    def op(self, *names: str):
        """Emit fixed-arity operations. SVTCA and GC use flag zero (Y and current)."""
        for name in names:
            if name not in _OPS:
                raise ValueError(f"unsupported instruction {name}")
            opcode, pop, push = _OPS[name]
            self._effect(pop, push)
            if name == "IF":
                self.branches.append((self.depth, None))
            elif name in ("ELSE", "EIF"):
                if not self.branches:
                    raise ValueError(f"unmatched {name}")
                depth, then = self.branches.pop()
                if name == "ELSE":
                    if then is not None:
                        raise ValueError("duplicate ELSE")
                    self.branches.append((depth, self.depth))
                    self.depth = depth
                elif self.depth != (depth if then is None else then):
                    raise ValueError("branches leave different stack depths")
            self.code.append(opcode)
        return self

    def load(self, slot: int):
        self.program.check_slot(slot)
        return self.push(slot).op("RS")

    def store(self, slot: int):
        self.program.check_slot(slot)
        return self.push(slot).op("SWAP", "WS")

    def call(self, name: str):
        """Only finished functions may be called, so recursion is impossible."""
        if name not in self.program.functions:
            raise ValueError(f"undefined function {name}")
        callee = self.program.functions[name]
        self.push(callee.index)
        self._effect(1 + callee.inputs, callee.peak)
        self.depth += callee.outputs - callee.peak
        self.operations += callee.operations
        self.code.append(0x2B)
        return self

    def jump_if(self, label: str):
        """Pop a condition and jump to a forward label on true (JROT)."""
        if label in self.labels or self.branches:
            raise ValueError("expected a forward jump outside IF")
        self.push(256).op("SWAP")  # PUSHW placeholder, then offset below condition
        self._effect(2, 0)
        self.jumps.setdefault(label, []).append((len(self.code), self.depth))
        self.code.append(0x78)
        return self

    def label(self, name: str):
        if name in self.labels or self.branches:
            raise ValueError("duplicate or nested label")
        self.labels.add(name)
        for position, depth in self.jumps.pop(name, []):
            offset = len(self.code) - position
            if self.depth != depth or offset > 32767:
                raise ValueError("jump has incompatible stack depth or offset")
            self.code[position - 3 : position - 1] = pack(">h", offset)
        return self

    def finish(self):
        if self.jumps or self.branches or self.depth != self.outputs:
            raise ValueError("unresolved jump, unclosed IF or incorrect return depth")
        self.operations += 1  # ENDF
        self.code = bytes(self.code)


class FontProgram:
    """Allocate disjoint Storage spans and install checked, named functions in fpgm."""

    def __init__(self):
        self.functions: dict[str, Function] = {}
        self.storage: dict[str, range] = {}
        self.size = 0
        self._defining = False

    def reserve(self, name: str, size: int = 1) -> int:
        if not name or name in self.storage or type(size) is not int or size <= 0:
            raise ValueError("invalid or duplicate Storage allocation")
        base = self.size
        if base + size > 65535:
            raise ValueError("Storage exceeds maxp capacity")
        self.size += size
        self.storage[name] = range(base, self.size)
        return base

    def check_slot(self, index: int):
        if not 0 <= index < self.size:
            raise ValueError("unallocated Storage address")

    @contextmanager
    def function(self, name: str, *, inputs: int = 0, outputs: int = 0):
        if self._defining:
            raise ValueError("nested FDEF")
        if not name or name in self.functions or len(self.functions) >= 256:
            raise ValueError("invalid or duplicate byte-sized function ID")
        if any(type(n) is not int or not 0 <= n <= 65535 for n in (inputs, outputs)):
            raise ValueError("invalid function signature")
        fn = Function(self, len(self.functions), inputs, outputs)
        self._defining = True
        try:
            yield fn
            fn.finish()
            self.functions[name] = fn
        finally:
            self._defining = False

    def install(self, font: TTFont):
        if "fpgm" in font or not self.functions or self._defining:
            raise ValueError("expected a new nonempty font program")
        data = bytearray()
        for fn in self.functions.values():
            data.extend((0xB0, fn.index, 0x2C))  # PUSHB, FDEF
            data.extend(fn.code)
            data.append(0x2D)
        table = newTable("fpgm")
        table.program = Program()
        table.program.fromBytecode(data)
        font["fpgm"] = table
        maxp = font["maxp"]
        maxp.maxStorage = max(maxp.maxStorage, self.size)
        maxp.maxFunctionDefs = max(maxp.maxFunctionDefs, len(self.functions))
        maxp.maxStackElements = max(
            maxp.maxStackElements, 1, *(f.peak for f in self.functions.values())
        )
        maxp.maxZones = 2
