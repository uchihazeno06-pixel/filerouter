import ctypes
import json
import os
import time
from pathlib import Path

from matcher import route_file

BASE_DIR = Path(__file__).resolve().parent
RULES_FILE = BASE_DIR / "rules.json"
LOG_FILE = BASE_DIR / "router.log"

MUTEX_NAME = "Global\\FileRouter_Background_Watcher_SingleInstance_v1"
ERROR_ALREADY_EXISTS = 183

TEMP_EXTENSIONS = {".crdownload", ".part", ".tmp", ".download", ".partial"}
POLL_INTERVAL_SEC = 1.5
STABILITY_CHECKS = 2
STABILITY_DELAY_SEC = 0.7

_mutex_handle = None


def log_event(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}\n"
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def acquire_single_instance_lock() -> bool:
    """Ensure only one watcher.pyw instance runs at a time on Windows."""
    global _mutex_handle
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        last_error = kernel32.GetLastError()
        if not handle or last_error == ERROR_ALREADY_EXISTS:
            if handle:
                kernel32.CloseHandle(handle)
            return False
        _mutex_handle = handle
        return True
    except Exception as exc:
        log_event(f"WARNING mutex check fallback: {exc}")
        return True


def load_config() -> dict:
    default_config = {
        "watch_path": str(Path.home() / "Downloads"),
        "allow_external_drives": False,
        "rules": [],
    }
    if not RULES_FILE.exists():
        return default_config
    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {**default_config, **data}
    except Exception as exc:
        log_event(f"ERROR loading rules.json: {exc}")
    return default_config


def is_temp_file(path: Path) -> bool:
    return path.suffix.lower() in TEMP_EXTENSIONS or path.name.startswith("~$")


def snapshot_existing_files(watch_dir: Path) -> dict[str, tuple[int, float]]:
    """Record files already present at startup so only newly arriving/changed files are acted on."""
    baseline: dict[str, tuple[int, float]] = {}
    if not watch_dir.exists() or not watch_dir.is_dir():
        return baseline

    try:
        for entry in watch_dir.iterdir():
            if not entry.is_file() or is_temp_file(entry):
                continue
            try:
                stat = entry.stat()
                baseline[str(entry.resolve())] = (stat.st_size, stat.st_mtime)
            except OSError:
                continue
    except OSError as exc:
        log_event(f"ERROR baselining watch folder {watch_dir}: {exc}")

    return baseline


def wait_until_file_ready(path: Path) -> bool:
    """Wait briefly until the file exists, isn't a temp download, and size stops changing."""
    if not path.exists() or not path.is_file():
        return False
    if is_temp_file(path):
        return False

    prev_size = -1
    stable_count = 0

    for _ in range(15):
        if not path.exists() or is_temp_file(path):
            return False
        try:
            current_size = path.stat().st_size
            with open(path, "rb"):
                pass
        except OSError:
            stable_count = 0
            time.sleep(STABILITY_DELAY_SEC)
            continue

        if current_size == prev_size:
            stable_count += 1
            if stable_count >= STABILITY_CHECKS:
                return True
        else:
            prev_size = current_size
            stable_count = 0

        time.sleep(STABILITY_DELAY_SEC)

    return False


def scan_watch_folder(watch_dir: Path, config: dict, seen_files: dict[str, tuple[int, float]]) -> None:
    if not watch_dir.exists() or not watch_dir.is_dir():
        return

    try:
        entries = list(watch_dir.iterdir())
    except OSError as exc:
        log_event(f"ERROR reading watch folder {watch_dir}: {exc}")
        return

    for entry in entries:
        if not entry.is_file() or is_temp_file(entry):
            continue

        resolved = str(entry.resolve())

        try:
            stat = entry.stat()
            signature = (stat.st_size, stat.st_mtime)
        except OSError:
            continue

        if seen_files.get(resolved) == signature:
            continue

        if not wait_until_file_ready(entry):
            continue

        try:
            after_stat = entry.stat()
            seen_files[resolved] = (after_stat.st_size, after_stat.st_mtime)
        except OSError:
            seen_files[resolved] = signature

        result = route_file(str(entry), config)
        status = result.get("status")
        if status == "moved":
            log_event(f"MOVED '{entry.name}' -> '{result.get('destination')}' ({result.get('reason')})")
            seen_files.pop(resolved, None)
        elif status == "blocked":
            log_event(f"BLOCKED '{entry.name}': {result.get('reason')}")
        elif status == "unmatched":
            log_event(f"UNMATCHED '{entry.name}'")


def run_watcher() -> None:
    if not acquire_single_instance_lock():
        return

    log_event("Watcher started.")
    config = load_config()
    active_watch_path = Path(config.get("watch_path") or (Path.home() / "Downloads"))
    seen_files = snapshot_existing_files(active_watch_path)
    last_rules_mtime = RULES_FILE.stat().st_mtime if RULES_FILE.exists() else None

    while True:
        try:
            if RULES_FILE.exists():
                mtime = RULES_FILE.stat().st_mtime
                if mtime != last_rules_mtime:
                    last_rules_mtime = mtime
                    config = load_config()
                    log_event("Reloaded rules.json.")
            else:
                config = load_config()

            watch_path = Path(config.get("watch_path") or (Path.home() / "Downloads"))
            if watch_path != active_watch_path:
                active_watch_path = watch_path
                seen_files = snapshot_existing_files(active_watch_path)

            scan_watch_folder(watch_path, config, seen_files)

            for path_str in list(seen_files.keys()):
                if not os.path.exists(path_str):
                    seen_files.pop(path_str, None)

        except Exception as exc:
            log_event(f"UNEXPECTED ERROR in watcher loop: {exc}")

        time.sleep(POLL_INTERVAL_SEC)


if __name__ == "__main__":
    run_watcher()