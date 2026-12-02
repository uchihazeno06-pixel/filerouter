import os
import re
import shutil
from pathlib import Path
from typing import Any


def normalize_text(text: str) -> str:
    """Lowercase and normalize separators so filenames match reliably."""
    cleaned = re.sub(r"[._\-\(\)\[\]\{\}]+", " ", text.lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def normalize_tokens(text: str) -> list[str]:
    """Split normalized text into tokens, also separating letters from digits (e.g. ift211 -> ift, 211)."""
    base = normalize_text(text)
    raw_parts = base.split()
    tokens: list[str] = []
    for part in raw_parts:
        tokens.append(part)
        split_alpha_num = re.findall(r"[a-z]+|\d+", part)
        if len(split_alpha_num) > 1:
            tokens.extend(split_alpha_num)
    return tokens


def get_drive_root(path_str: str) -> str:
    """Return normalized uppercase Windows drive root like 'C:\\' or 'K:\\'."""
    if not path_str:
        return ""
    drive, _ = os.path.splitdrive(os.path.abspath(path_str))
    return (drive.upper() + "\\") if drive else ""


def is_destination_allowed(dest_dir: str, rule: dict[str, Any], global_allow_external: bool = False) -> tuple[bool, str]:
    """Enforce C:\\ default policy unless explicitly overridden."""
    if not dest_dir or not dest_dir.strip():
        return False, "Destination path is empty."

    drive_root = get_drive_root(dest_dir)
    if not drive_root:
        return False, "Could not resolve target drive."

    if drive_root != "C:\\":
        rule_allowed = bool(rule.get("allow_non_c", False))
        if not (rule_allowed or global_allow_external):
            return False, f"Blocked non-C: drive ({drive_root}). Enable permission on this rule to allow."
        if not os.path.exists(drive_root):
            return False, f"Target drive {drive_root} is currently disconnected or unavailable."

    return True, "Allowed"


def _term_matches(term: str, norm_stem: str, stem_tokens: set[str]) -> bool:
    norm_term = normalize_text(term)
    if not norm_term:
        return False
    if " " in norm_term:
        return f" {norm_term} " in f" {norm_stem} "
    return norm_term in stem_tokens or norm_term in norm_stem.split()


def match_rule(filename: str, rule: dict[str, Any]) -> bool:
    """Evaluate a single rule against a filename."""
    if not rule.get("enabled", True):
        return False

    path_obj = Path(filename)
    ext = path_obj.suffix.lower().lstrip(".")
    norm_stem = normalize_text(path_obj.stem)
    stem_tokens = set(normalize_tokens(path_obj.stem))

    # Optional extension filter
    allowed_exts = [
        str(e).lower().lstrip(".").strip()
        for e in (rule.get("extensions") or [])
        if str(e).strip()
    ]
    if allowed_exts and ext not in allowed_exts:
        return False

    # Optional exclude filter
    excludes = [str(x).strip() for x in (rule.get("excludes") or []) if str(x).strip()]
    for ex in excludes:
        if _term_matches(ex, norm_stem, stem_tokens):
            return False

    cond_type = str(rule.get("condition_type") or "all").strip().lower()
    # Backward-compatible aliases
    if cond_type == "all_tokens":
        cond_type = "all"
    elif cond_type in {"any_phrase", "any_token"}:
        cond_type = "any"

    values = [str(v).strip() for v in (rule.get("values") or []) if str(v).strip()]

    if cond_type == "extension_only":
        return bool(allowed_exts) and ext in allowed_exts

    if not values:
        return False

    if cond_type == "all":
        return all(_term_matches(v, norm_stem, stem_tokens) for v in values)

    if cond_type == "any":
        return any(_term_matches(v, norm_stem, stem_tokens) for v in values)

    if cond_type == "starts_with":
        for v in values:
            nv = normalize_text(v)
            if nv and norm_stem.startswith(nv):
                return True
        return False

    return False


def find_matching_rule(filename: str, rules: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return the first enabled rule (top-to-bottom priority) that matches filename."""
    for rule in rules:
        if match_rule(filename, rule):
            return rule
    return None


def resolve_unique_destination(dest_dir: str, filename: str) -> Path:
    """Prevent overwriting existing files by appending (1), (2), etc."""
    target_folder = Path(dest_dir)
    target_folder.mkdir(parents=True, exist_ok=True)

    candidate = target_folder / filename
    if not candidate.exists():
        return candidate

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        numbered = target_folder / f"{stem} ({counter}){suffix}"
        if not numbered.exists():
            return numbered
        counter += 1


def route_file(file_path: str, config: dict[str, Any]) -> dict[str, Any]:
    """Check rules for file_path and move it if matched and allowed."""
    src = Path(file_path)
    if not src.exists() or not src.is_file():
        return {"status": "missing", "file": str(src)}

    rules = config.get("rules") or []
    global_allow_external = bool(config.get("allow_external_drives", False))

    matched_rule = find_matching_rule(src.name, rules)
    if not matched_rule:
        return {"status": "unmatched", "file": str(src)}

    dest_dir = str(matched_rule.get("destination") or "").strip()
    allowed, reason = is_destination_allowed(dest_dir, matched_rule, global_allow_external)
    if not allowed:
        return {
            "status": "blocked",
            "file": str(src),
            "rule": matched_rule.get("name", "Unnamed"),
            "reason": reason,
        }

    final_dest = resolve_unique_destination(dest_dir, src.name)
    shutil.move(str(src), str(final_dest))
    return {
        "status": "moved",
        "file": str(src),
        "destination": str(final_dest),
        "rule": matched_rule.get("name", "Unnamed"),
        "reason": "Moved successfully",
    }