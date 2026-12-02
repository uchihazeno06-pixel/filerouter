# FileRouter

A lightweight, local-first Windows background file organizer with a browser-based rule manager. FileRouter watches a target folder (such as `Downloads`) and automatically moves newly arriving files into destination folders based on customizable rules—with zero external dependencies.

## Features

- **Silent Background Watcher (`watcher.pyw`):** Runs quietly via `pythonw.exe`, waits for active downloads (`.crdownload`, `.part`, `.tmp`) to finish writing, and reloads `rules.json` automatically on edit.
- **Single-Instance Protection:** Uses a Windows named mutex (`Global\FileRouter_Background_Watcher_SingleInstance_v1`) so duplicate watcher processes never collide.
- **Local Web Rule Manager (`ui_server.py` + `index.html`):** Runs on `http://127.0.0.1:48731` to add, edit, reorder, enable/disable, delete, and test rules in plain English, auto-saving every change to `rules.json`.
- **Flexible Matching Engine (`matcher.py`):**
  - **Match modes:** `Contains ALL`, `Contains ANY`, `Starts With`, and `Extension Only`
  - **Filters:** Optional extension filtering and exclude keywords
  - **Smart normalization:** Handles separators (`_`, `-`, `.`, brackets) and splits letter-number tokens (e.g., `ift211` matches `ift` and `211`)
  - **Safe naming:** Appends `(1)`, `(2)`, etc. instead of overwriting existing files
- **Drive Guardrails:** Restricts moves to `C:\` by default unless non-`C:` destinations are explicitly permitted per rule or globally.

## Project Structure

- `watcher.pyw` — Background folder monitor and file-stability checker
- `ui_server.py` — Local HTTP server (`127.0.0.1:48731`) serving the rule UI and REST API
- `index.html` — Single-page web interface for managing and testing rules
- `matcher.py` — Filename normalization, rule evaluation, drive checks, and safe file moving
- `rules.json` — Configuration file storing `watch_path`, drive permissions, and ordered rules
- `start_ui.bat` — One-click launcher for the rule manager web UI
- `kill_watchers.bat` — Stops all running `pythonw.exe` background watcher instances

## Requirements

- Windows 10 / 11
- Python 3.10+ (standard library only; no `pip install` packages required)

## Usage

### 1. Open the Rule Manager UI
Double-click `start_ui.bat` (or run `python ui_server.py`). Your browser will open `http://127.0.0.1:48731`, where you can set your watched folder, create rules, and test filenames against them. Click **Stop UI Server** in the top-right corner when finished.

### 2. Run the Background Watcher
Launch `watcher.pyw` (double-click it in File Explorer or run `start "" pythonw watcher.pyw`). It runs silently in the background and automatically picks up rule changes saved to `rules.json`.

### 3. Stop the Background Watcher
Double-click `kill_watchers.bat` whenever you want to terminate running `pythonw.exe` watcher processes.
