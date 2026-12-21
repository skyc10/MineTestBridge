"""MineTestBridge SDK for same-host isolated game tests."""

from .bridge import Bridge, scenario
from .capture import Capture
from .protocol import PROTOCOL, BridgeError, canonical, loads, validate
from .reproduction import Reproduction

__version__ = "0.2.0"
__all__ = ["Bridge", "BridgeError", "Capture", "PROTOCOL", "Reproduction",
           "canonical", "loads", "scenario", "validate"]
