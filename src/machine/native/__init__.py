from src.machine.native.core import (
    BASE,
    BF_BANK,
    CAP,
    PAGE_SIZE,
    PROMPT,
    QUANTUM,
    RAM,
    ROW,
    SCREEN,
    SCREEN_PAGE,
    SIZE,
    SLOTS,
    STEPS,
    D,
    Effect,
    GlyphField,
    GlyphInput,
    MachineBase,
)
from src.machine.native.core import USER_STEPS as _USER_STEPS
from src.machine.native.exec import ExecMixin

USER_STEPS = _USER_STEPS


class NativeMachine(ExecMixin):
    """Concrete native machine assembled from the shared machine mixins."""


__all__ = [
    "BASE",
    "BF_BANK",
    "CAP",
    "PAGE_SIZE",
    "PROMPT",
    "QUANTUM",
    "RAM",
    "ROW",
    "SCREEN",
    "SCREEN_PAGE",
    "SIZE",
    "SLOTS",
    "STEPS",
    "USER_STEPS",
    "D",
    "Effect",
    "GlyphField",
    "GlyphInput",
    "MachineBase",
    "NativeMachine",
]
