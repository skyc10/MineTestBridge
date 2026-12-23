"""MineTestBridge SDK for same-host isolated game tests."""

from .bridge import Bridge, scenario
from .batch import preflight_batch, run_batch
from .camera import camera_angles, camera_scenario
from .capture import Capture
from .protocol import PROTOCOL, BridgeError, canonical, loads, validate
from .reproduction import Reproduction

__version__ = "1.0.0"
__all__ = ["Bridge", "BridgeError", "Capture", "PROTOCOL", "Reproduction",
           "camera_angles", "camera_scenario", "canonical", "loads", "scenario", "validate",
           "preflight_batch", "run_batch"]
