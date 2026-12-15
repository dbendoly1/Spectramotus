"""
Finds the character folder (clips + base image).

Swap characters by swapping USB drives: put a folder named "spectramotus"
(configurable: character_folder) at the top of the drive. At startup we use
the first one found on a removable drive, otherwise the project's assets/ folder.

Expected layout (same for USB and assets/):
    spectramotus/
        base*.jpg     still image shown between clips (e.g. baseimg.jpg, base_img.jpg)
        idle*.mp4  look_left*.mp4  look_right*.mp4  wave*.mp4  thumbs_up*.mp4  gesture*.mp4

    Every clip type can have several clips: name.mp4 or name_<anything>.mp4
    (wave.mp4, wave_2.mp4, wave_both_hands.mp4, ...). One is picked each time,
    cycling through all of them in shuffled order.
"""
import glob
import logging
import os
import string
import sys
from pathlib import Path
from typing import Dict, List

logger = logging.getLogger("assets")

PROJECT_ASSETS = Path(__file__).resolve().parent.parent / "assets"


def find_asset_root(cfg: dict) -> Path:
    name = cfg.get("character_folder", "spectramotus")
    for candidate in _usb_candidates(name):
        if os.path.isdir(candidate):
            logger.info(f"Using character from USB: {candidate}")
            return Path(candidate)
    logger.info(f"No USB '{name}' folder found; using {PROJECT_ASSETS}")
    return PROJECT_ASSETS


def _usb_candidates(name: str) -> List[str]:
    if sys.platform == "win32":
        # Any drive except C:
        return [f"{letter}:\\{name}" for letter in string.ascii_uppercase if letter not in "ABC"]
    # Raspberry Pi OS desktop auto-mounts USB drives at /media/<user>/<label>
    return sorted(glob.glob(f"/media/*/*/{name}") + glob.glob(f"/media/*/{name}") + glob.glob(f"/mnt/*/{name}"))


def clips_with_prefix(asset_root: Path, prefix: str) -> List[Path]:
    """
    All clips named after a prefix: "wave" -> wave.mp4, wave_2.mp4,
    wave_both_hands.mp4, ... (name, or name + "_" + anything; any upper/lower case).
    """
    if not asset_root.is_dir():
        return []
    prefix = prefix.lower()
    return sorted(
        f for f in asset_root.iterdir()
        if f.suffix.lower() == ".mp4"
        and not f.name.startswith(".")  # skip macOS "._" files
        and (f.stem.lower() == prefix or f.stem.lower().startswith(prefix + "_"))
    )


def build_clip_pools(asset_root: Path, cfg: dict) -> Dict[str, List[Path]]:
    """
    trigger -> clips to pick from. Uses config 'clips' (trigger -> file name
    prefix); if a trigger has no clips, its 'clip_fallbacks' prefixes are used.
    """
    fallbacks = cfg.get("clip_fallbacks") or {}
    pools = {}
    for trigger, prefix in (cfg.get("clips") or {}).items():
        clips = clips_with_prefix(asset_root, prefix)
        if not clips:
            for other in fallbacks.get(trigger, []):
                clips += clips_with_prefix(asset_root, other)
        pools[trigger] = clips
    return pools
