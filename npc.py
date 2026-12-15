import logging
import random
import time
from pathlib import Path
from typing import Dict, List

from detectors.events import Event
from utils.cooldown import CooldownManager

# Lower number = more important. If several reactions are detected at once,
# or while waiting for an idle clip to finish, the most important one wins.
PRIORITY = {"thumbs_up": 0, "wave": 1, "look_left": 2, "look_right": 2}
GESTURES = {"thumbs_up", "wave"}


class ShuffleBag:
    """Hands out items in shuffled order: all of them before any repeats, never the same twice in a row."""

    def __init__(self, items: List[Path]):
        self.items = list(items)
        self._bag = []
        self._last = None

    def next(self) -> Path:
        if not self._bag:
            self._bag = random.sample(self.items, len(self.items))
            # The next pick is the end of the list: don't let it repeat the previous one.
            if len(self._bag) > 1 and self._bag[-1] == self._last:
                self._bag[0], self._bag[-1] = self._bag[-1], self._bag[0]
        self._last = self._bag.pop()
        return self._last


class NPC:
    """
    Decides what the portrait plays.

    - Someone in front: idle clips, one after another, with idle.pause_seconds between them.
    - Reactions (wave, thumbs_up, look_left, look_right) play as soon as they are detected.
      Clips are never cut short: if an idle clip is playing, the reaction waits
      (only one waits -- the most important) and plays right after the idle,
      if it still makes sense then (gestures: someone still in front; looks: nobody in front).
    - After a reaction clip there are clip_gap_seconds of quiet with detection paused.
    """

    def __init__(self, cfg: dict, media, pools: Dict[str, List[Path]]):
        self.media = media
        self.cooldown = CooldownManager(cfg.get("cooldowns", {}))
        self.bags = {trigger: ShuffleBag(clips) for trigger, clips in pools.items() if clips}
        self.idle_pause = float((cfg.get("idle") or {}).get("pause_seconds", 2.0))
        self.clip_gap = float(cfg.get("clip_gap_seconds", 3.0))
        # false: detection is off during idle clips too (lightest; gestures made
        # during an idle are then not noticed)
        self.detect_during_idle = bool(cfg.get("detect_during_idle", True))
        self.waiting = None              # the one reaction waiting for an idle clip to finish
        self._idle_playing = False       # the current clip is an idle clip
        self._after_reaction = False     # the last clip was a reaction (not an idle)
        self.logger = logging.getLogger("npc")

    def detection_allowed(self, now: float) -> bool:
        """Detection runs except during reaction clips and the quiet gap after them."""
        if self.media.is_busy():
            return self._idle_playing and self.detect_during_idle
        if self._after_reaction:
            return now - self.media.last_finished >= self.clip_gap
        return True

    def update(self, events: List[Event], in_front: bool):
        """Called after every detection frame with that frame's events."""
        ready = [e for e in events if e.kind in self.bags and self.cooldown.is_ready(e.kind)]
        event = min(ready, key=self._priority) if ready else None

        if self.media.is_busy():
            # An idle clip is playing (detection is off during reactions): wait for it to finish.
            if event and (self.waiting is None or self._priority(event) <= self._priority(self.waiting)):
                self.logger.info(f"{event.kind} detected; will play after the idle clip")
                self.waiting = event
            return

        if self.waiting is not None:
            waiting, self.waiting = self.waiting, None
            still_fits = in_front if waiting.kind in GESTURES else not in_front
            if not still_fits:
                self.logger.info(f"Dropped waiting {waiting.kind} (no longer fits)")
            elif event is None or self._priority(waiting) <= self._priority(event):
                event = waiting

        if event is not None:
            self._play_reaction(event)
            return

        # Idle clips while someone is in front, with a pause between clips.
        if not in_front or "idle" not in self.bags:
            return
        pause = self.clip_gap if self._after_reaction else self.idle_pause
        if time.monotonic() - self.media.last_finished >= pause:
            clip = self.bags["idle"].next()
            if self.media.play_file(clip):
                self.logger.info(f"Idle: {clip.name}")
                self._idle_playing = True
                self._after_reaction = False

    @staticmethod
    def _priority(event: Event) -> int:
        return PRIORITY.get(event.kind, 99)

    def _play_reaction(self, event: Event):
        clip = self.bags[event.kind].next()
        if self.media.play_file(clip):
            self.logger.info(f"Reaction: {event.kind} -> {clip.name} (confidence {event.confidence:.2f})")
            self.cooldown.record(event.kind)
            self._idle_playing = False
            self._after_reaction = True
