import json
import os
import socket
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from matcher import find_matching_rule, get_drive_root, is_destination_allowed, normalize_text

BASE_DIR = Path(__file__).resolve().parent
RULES_FILE = BASE_DIR / "rules.json"
UI_FILE = BASE_DIR / "index.html"
HOST = "127.0.0.1"
PORT = 48731


def default_config() -> dict:
    return {
        "watch_path": str(Path.home() / "Downloads"),
        "allow_external_drives": False,
        "rules": [],
    }


def load_rules_config() -> dict:
    cfg = default_config()
    if not RULES_FILE.exists():
        save_rules_config(cfg)
        return cfg
    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except Exception:
        pass
    if not isinstance(cfg.get("rules"), list):
        cfg["rules"] = []
    return cfg


def _parse_line_list(raw_val) -> list[str]:
    if isinstance(raw_val, str):
        return [line.strip() for line in raw_val.splitlines() if line.strip()]
    if isinstance(raw_val, list):
        return [str(v).strip() for v in raw_val if str(v).strip()]
    return []


def sanitize_rule(raw: dict) -> dict:
    cond_type = str(raw.get("condition_type") or "all").strip().lower()
    if cond_type == "all_tokens":
        cond_type = "all"
    elif cond_type in {"any_phrase", "any_token"}:
        cond_type = "any"
    if cond_type not in {"all", "any", "starts_with", "extension_only"}:
        cond_type = "all"

    values = _parse_line_list(raw.get("values"))
    excludes = _parse_line_list(raw.get("excludes"))

    raw_exts = raw.get("extensions")
    if isinstance(raw_exts, str):
        extensions = [
            part.strip().lower().lstrip(".")
            for part in raw_exts.replace(";", ",").replace("\n", ",").split(",")
            if part.strip()
        ]
    elif isinstance(raw_exts, list):
        extensions = [str(e).strip().lower().lstrip(".") for e in raw_exts if str(e).strip()]
    else:
        extensions = []

    dest = str(raw.get("destination") or "").strip()
    rule_id = str(raw.get("id") or "").strip() or f"rule-{uuid.uuid4().hex[:8]}"
    name = str(raw.get("name") or "").strip() or "Untitled Rule"

    return {
        "id": rule_id,
        "name": name,
        "enabled": bool(raw.get("enabled", True)),
        "condition_type": cond_type,
        "values": values,
        "excludes": excludes,
        "extensions": extensions,
        "destination": dest,
        "allow_non_c": bool(raw.get("allow_non_c", False)),
    }


def save_rules_config(payload: dict) -> dict:
    current = load_rules_config()
    watch_path = str(payload.get("watch_path") or current.get("watch_path") or (Path.home() / "Downloads")).strip()
    allow_external = bool(payload.get("allow_external_drives", current.get("allow_external_drives", False)))
    raw_rules = payload.get("rules")
    if not isinstance(raw_rules, list):
        raw_rules = current.get("rules", [])

    cleaned = {
        "watch_path": watch_path,
        "allow_external_drives": allow_external,
        "rules": [sanitize_rule(r) for r in raw_rules if isinstance(r, dict)],
    }

    with open(RULES_FILE, "w", encoding="utf-8") as f:
        json.dump(cleaned, f, indent=2)

    return cleaned


def is_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


class RuleBuilderHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send_json(self, data: dict, status: int = 200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html_text: str, status: int = 200):
        body = html_text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path_only = self.path.split("?", 1)[0]
        if path_only in ("/", "/index.html"):
            if UI_FILE.exists():
                self._send_html(UI_FILE.read_text(encoding="utf-8"))
            else:
                self._send_html("<h1>index.html not found</h1>", status=404)
            return

        if path_only == "/api/rules":
            self._send_json(load_rules_config())
            return

        self._send_json({"error": "Not found"}, status=404)

    def do_POST(self):
        path_only = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"

        try:
            body = json.loads(raw_body) if raw_body.strip() else {}
        except Exception:
            self._send_json({"error": "Invalid JSON payload"}, status=400)
            return

        if path_only == "/api/rules":
            try:
                saved = save_rules_config(body)
                self._send_json({"ok": True, "config": saved})
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=500)
            return

        if path_only == "/api/test-match":
            sample_name = str(body.get("filename") or "").strip()
            cfg = body.get("config") if isinstance(body.get("config"), dict) else load_rules_config()
            rules = [sanitize_rule(r) for r in (cfg.get("rules") or []) if isinstance(r, dict)]
            global_ext = bool(cfg.get("allow_external_drives", False))

            matched = find_matching_rule(sample_name, rules)
            if not matched:
                self._send_json({
                    "matched": False,
                    "normalized": normalize_text(Path(sample_name).stem),
                    "message": "No rule matched this filename.",
                })
                return

            dest = matched.get("destination", "")
            allowed, reason = is_destination_allowed(dest, matched, global_ext)
            self._send_json({
                "matched": True,
                "normalized": normalize_text(Path(sample_name).stem),
                "rule": matched,
                "drive": get_drive_root(dest),
                "allowed": allowed,
                "reason": reason,
            })
            return

        if path_only == "/api/shutdown":
            self._send_json({"ok": True, "message": "Shutting down rule builder server."})
            threading.Thread(target=self._stop_server, daemon=True).start()
            return

        self._send_json({"error": "Not found"}, status=404)

    def _stop_server(self):
        os._exit(0)


def main():
    url = f"http://{HOST}:{PORT}"
    if is_port_in_use(HOST, PORT):
        webbrowser.open(url)
        return

    load_rules_config()
    server = ThreadingHTTPServer((HOST, PORT), RuleBuilderHandler)
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()