"""Optional machine debugger."""

from . import history
from .disasm import StopAddresses
from .views import install

__all__ = ["StopAddresses", "history", "install"]
