import os
import stat
import sys
import re
from pathlib import Path


DEFAULT_LAYOUT = {
    "MOVIES_DIR": "media/movies",
    "TV_DIR": "media/tv",
    "COMPLETE_DIR": "downloads/torrents/complete",
    "INCOMPLETE_DIR": "downloads/torrents/incomplete",
}


def media_layout(settings):
    layout = {key: settings.get(key, default) for key, default in DEFAULT_LAYOUT.items()}
    paths = []
    for value in layout.values():
        parts = value.split("/")
        if any(not re.fullmatch(r"[\w.-][\w .-]*", part) or part in (".", "..")
               or part.endswith(" ") for part in parts):
            raise ValueError("Use disk-relative directory names without traversal or shell characters: " + value)
        path = Path(value)
        if any(path == other or path in other.parents or other in path.parents for other in paths):
            raise ValueError("Media libraries and download directories must be separate: " + value)
        paths.append(path)
    return layout


def required_dirs(settings):
    layout = media_layout(settings)
    return (layout["MOVIES_DIR"], layout["TV_DIR"], layout["COMPLETE_DIR"] + "/movies",
            layout["COMPLETE_DIR"] + "/tv", layout["INCOMPLETE_DIR"])


def check(root="/data", device="/expected-device"):
    expected = os.stat(device)
    actual = os.stat(root)
    if not stat.S_ISBLK(expected.st_mode) or actual.st_dev != expected.st_rdev:
        raise RuntimeError("Media filesystem does not match expected UUID device")
    for rel in (() if os.environ.get("GUARD_KIND") == "data" else required_dirs(os.environ)):
        p = Path(root) / rel
        if not p.is_dir() or p.resolve() != p or p.stat().st_dev != actual.st_dev:
            raise RuntimeError("Missing, redirected or cross-filesystem media directory: " + rel)
    return True


if __name__ == "__main__":
    try:
        check()
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
