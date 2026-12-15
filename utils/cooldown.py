import time
from typing import Dict


class CooldownManager:
    """Per-trigger cooldown windows (seconds) to avoid rapid re-triggers."""

    def __init__(self, cooldowns: Dict[str, float]):
        self.cooldowns = cooldowns
        self.last_trigger_time: Dict[str, float] = {}

    def is_ready(self, trigger: str) -> bool:
        last = self.last_trigger_time.get(trigger)
        return last is None or time.monotonic() - last >= self.cooldowns.get(trigger, 0)

    def record(self, trigger: str):
        self.last_trigger_time[trigger] = time.monotonic()
