import datetime as dt
import json
from pathlib import Path
import subprocess
import time
from urllib.request import urlopen

ROOT = Path.home() / ".local/state/pi-tv"
TARGETS = {"home", "fireplace", "oneplay", "jellyfin", "netflix", "spotify", "youtube"}
PHASES = {"starting", "connecting", "playing", "paused", "buffering", "cued", "ended", "error", "autoplay-blocked"}
JOURNAL_PRIORITY = {"INFO": 6, "WARNING": 4}


def journal_and_disk(level, event, details, now, root=ROOT, mirror=True):
    stamp = dt.datetime.fromtimestamp(now).astimezone()
    record = {"time": stamp.isoformat(timespec="seconds"), "level": level, "event": event, **details}
    line = json.dumps(record, ensure_ascii=True)
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / f"{stamp.date()}.jsonl"
    if not path.exists() or path.stat().st_size < 2 * 1024 * 1024:
        with path.open("a", encoding="utf-8") as file:
            print(line, file=file)
    if mirror:
        print(f"<{JOURNAL_PRIORITY[level]}>{line}", flush=True)


def prune(root, now):
    today = dt.datetime.fromtimestamp(now).date()
    cutoff = today - dt.timedelta(days=13)
    for path in (root / "logs").glob("????-??-??.jsonl"):
        try:
            day = dt.date.fromisoformat(path.stem)
        except ValueError:
            continue
        if day < cutoff:
            path.unlink()


def service(unit):
    result = subprocess.run(
        ["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "Result", "-p", "NRestarts"],
        capture_output=True, text=True, timeout=4, check=False,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def status(port):
    try:
        with urlopen(f"http://127.0.0.1:{port}/status", timeout=3) as response:
            payload = json.loads(response.read(8192))
            return payload if isinstance(payload, dict) else None
    except (OSError, ValueError):
        return None


def classify(launcher, fire_unit, menu, player, previous, now):
    target = (menu or {}).get("target")
    if target not in TARGETS:
        target = None
    run_fire = target == "fireplace" or fire_unit.get("ActiveState") == "active"
    phase = (player or {}).get("phase")
    if phase not in PHASES:
        phase = None
    error = (player or {}).get("error")
    quality = (player or {}).get("quality")
    scene = (player or {}).get("scene")
    snapshot = {
        "target": target,
        "launcher": launcher.get("ActiveState"),
        "launcher_restarts": launcher.get("NRestarts"),
        "fireplace": fire_unit.get("ActiveState"),
        "fireplace_restarts": fire_unit.get("NRestarts"),
        "phase": phase if run_fire else None,
        "scene": scene if run_fire and scene in {"fireplace", "nature", "rain"} else None,
        "quality": quality if run_fire and quality in {"tiny","small","medium","large","hd720","hd1080","hd1440","hd2160","highres","auto"} else None,
    }
    playback = {}
    if run_fire and phase == "playing":
        position = (player or {}).get("position")
        if isinstance(position, (int, float)):
            old = previous.get("playback", {})
            previous_position = old.get("position")
            same_scene = previous.get("snapshot", {}).get("scene") == snapshot["scene"]
            still = same_scene and isinstance(previous_position, (int, float)) and abs(position - previous_position) < .05
            playback = {"position": position, "unchanged_since": old["unchanged_since"] if still else now}

    if launcher.get("ActiveState") != "active":
        return snapshot, playback, "launcher_down"
    if menu is None:
        return snapshot, playback, "launcher_unresponsive"
    if not run_fire:
        return snapshot, playback, None
    if fire_unit.get("ActiveState") != "active":
        return snapshot, playback, "fireplace_service_down"
    if player is None:
        return snapshot, playback, "fireplace_unresponsive"
    updated = (player or {}).get("updated")
    if isinstance(updated, (int, float)) and now - updated > 90:
        return snapshot, playback, "player_status_stale"
    if phase == "error":
        return snapshot, playback, f"player_error_{error}" if isinstance(error, int) else "player_error"
    if phase in {"autoplay-blocked", "ended"}:
        return snapshot, playback, phase
    if phase in {None, "starting", "connecting", "buffering", "cued"}:
        return snapshot, playback, "fireplace_not_playing"
    if playback and now - playback["unchanged_since"] >= 120:
        return snapshot, playback, "fireplace_stalled"
    return snapshot, playback, None


def check():
    now = time.time()
    path = ROOT / "health.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    launcher = service("pi-tv.service")
    fire_unit = service("pi-fireplace.service")
    menu = status(8773)
    player = status(8769) if (menu or {}).get("target") == "fireplace" or fire_unit.get("ActiveState") == "active" else None
    snapshot, playback, issue = classify(launcher, fire_unit, menu, player, previous, now)
    issue_since = previous.get("issue_since", now) if issue == previous.get("issue") else now
    reported = previous.get("reported")
    if snapshot != previous.get("snapshot"):
        journal_and_disk("INFO", "state_changed", snapshot, now)
    if issue is not None and issue != reported and now - issue_since >= 55:
        journal_and_disk("WARNING", "issue", {"issue": issue, **snapshot}, now)
        reported = issue
    elif issue is None and reported is not None:
        journal_and_disk("INFO", "recovered", {"previous_issue": reported, **snapshot}, now)
        reported = None
    heartbeat = previous.get("heartbeat", 0)
    if now - heartbeat >= 3600:
        journal_and_disk("INFO", "heartbeat", {"issue": issue, **snapshot}, now)
        heartbeat = now
    prune(ROOT, now)
    draft = path.with_suffix(".next")
    draft.write_text(json.dumps({
        "snapshot": snapshot, "playback": playback, "issue": issue,
        "issue_since": issue_since, "reported": reported, "heartbeat": heartbeat,
    }), encoding="utf-8")
    draft.replace(path)


if __name__ == "__main__":
    check()

