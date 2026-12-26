"""Optional machine debugger."""

from src.debugger import history
from src.debugger.disasm import StopAddresses
from src.debugger.views import install

__all__ = ["StopAddresses", "history", "install"]
