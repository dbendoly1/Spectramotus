import time
from dataclasses import dataclass, field


@dataclass
class Event:
    """Something a detector noticed. Detectors return events; the NPC decides what to play."""

    kind: str  # "look_left", "look_right", "wave" or "thumbs_up"
    confidence: float = 1.0
    timestamp: float = field(default_factory=time.monotonic)
