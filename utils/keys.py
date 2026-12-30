"""
"Any key pressed?" check that works no matter which window has focus
(VLC opens its own window, so normal window key events never reach us).

- Windows: polls GetAsyncKeyState.
- Linux / Raspberry Pi: reads keyboard events from /dev/input (works on X11,
  Wayland and console). Keyboards plugged in while the app runs are picked
  up within a couple of seconds. The user must be in the 'input' group (the
  default Pi user is): `sudo usermod -aG input $USER`, then log out and back in.
"""
import logging
import os
import struct
import sys
import time

logger = logging.getLogger("keys")

_EV_KEY = 1
_KEY_DOWN = 1
_EVENT = struct.Struct("llHHi")  # struct input_event: time (2 longs), type, code, value
_RESCAN_SECONDS = 2.0            # how often to look for newly plugged-in keyboards


class KeyListener:
    def __init__(self):
        self._fds = {}        # "event3" -> open file descriptor
        self._warned = set()  # devices we already warned about
        self._next_scan = 0.0
        if sys.platform == "win32":
            import ctypes
            self._get_state = ctypes.windll.user32.GetAsyncKeyState
        self.pressed()  # clear key presses made before startup (e.g. Enter to launch)

    def pressed(self) -> bool:
        """True if any key was pressed since the last call."""
        if sys.platform == "win32":
            # 0x08..0xFE are keyboard keys (0x01-0x06 are mouse buttons).
            # 0x8000 = held now, 0x0001 = pressed since last poll; check all keys, no short-circuit.
            return any([self._get_state(vk) & 0x8001 for vk in range(0x08, 0xFF)])

        if time.monotonic() >= self._next_scan:
            self._open_new_keyboards()
            self._next_scan = time.monotonic() + _RESCAN_SECONDS

        hit = False
        for name, fd in list(self._fds.items()):
            try:
                data = os.read(fd, _EVENT.size * 64)
            except BlockingIOError:
                continue  # no new events
            except OSError:
                os.close(fd)  # keyboard unplugged
                del self._fds[name]
                continue
            for i in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                _, _, ev_type, _, value = _EVENT.unpack_from(data, i)
                if ev_type == _EV_KEY and value == _KEY_DOWN:
                    hit = True
        return hit

    def _open_new_keyboards(self):
        try:
            with open("/proc/bus/input/devices") as f:
                devices = f.read().split("\n\n")
        except OSError:
            return
        for dev in devices:
            handlers = next((line for line in dev.splitlines() if line.startswith("H: Handlers=")), "")
            if "kbd" not in handlers:
                continue
            for name in handlers.split("=", 1)[1].split():
                if not name.startswith("event") or name in self._fds:
                    continue
                try:
                    self._fds[name] = os.open(f"/dev/input/{name}", os.O_RDONLY | os.O_NONBLOCK)
                    logger.info(f"Listening for key presses on /dev/input/{name}")
                except OSError as exc:
                    if name not in self._warned:
                        self._warned.add(name)
                        logger.warning(f"Can't read /dev/input/{name} ({exc}); add your user to the 'input' group")

    def close(self):
        for fd in self._fds.values():
            os.close(fd)
        self._fds = {}
