"""
"Any key pressed?" check that works no matter which window has focus
(VLC opens its own window, so normal window key events never reach us).

- Windows: polls GetAsyncKeyState.
- Linux / Raspberry Pi: reads keyboard events from /dev/input (works on X11,
  Wayland and console). The user must be in the 'input' group (the default
  Pi user is): `sudo usermod -aG input $USER`, then log out and back in.
"""
import logging
import os
import struct
import sys

logger = logging.getLogger("keys")

_EV_KEY = 1
_KEY_DOWN = 1
_EVENT = struct.Struct("llHHi")  # struct input_event: time (2 longs), type, code, value


class KeyListener:
    def __init__(self):
        self._fds = []
        if sys.platform == "win32":
            import ctypes
            self._get_state = ctypes.windll.user32.GetAsyncKeyState
            self.pressed()  # clear key presses made before startup (e.g. Enter to launch)
        else:
            self._open_linux_keyboards()

    def pressed(self) -> bool:
        """True if any key was pressed since the last call."""
        if sys.platform == "win32":
            # 0x08..0xFE are keyboard keys (0x01-0x06 are mouse buttons).
            # 0x8000 = held now, 0x0001 = pressed since last poll; check all keys, no short-circuit.
            return any([self._get_state(vk) & 0x8001 for vk in range(0x08, 0xFF)])

        hit = False
        for fd in self._fds:
            try:
                data = os.read(fd, _EVENT.size * 64)
            except BlockingIOError:
                continue  # no new events
            except OSError:
                continue
            for i in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                _, _, ev_type, _, value = _EVENT.unpack_from(data, i)
                if ev_type == _EV_KEY and value == _KEY_DOWN:
                    hit = True
        return hit

    def _open_linux_keyboards(self):
        try:
            with open("/proc/bus/input/devices") as f:
                devices = f.read().split("\n\n")
        except OSError:
            devices = []
        for dev in devices:
            handlers = next((line for line in dev.splitlines() if line.startswith("H: Handlers=")), "")
            if "kbd" not in handlers:
                continue
            for name in handlers.split("=", 1)[1].split():
                if name.startswith("event"):
                    try:
                        self._fds.append(os.open(f"/dev/input/{name}", os.O_RDONLY | os.O_NONBLOCK))
                    except OSError as exc:
                        logger.warning(f"Can't read /dev/input/{name} ({exc}); add your user to the 'input' group")
        if not self._fds:
            logger.warning("No keyboard found for quit-on-any-key; use Ctrl+C to quit")

    def close(self):
        for fd in self._fds:
            os.close(fd)
        self._fds = []
