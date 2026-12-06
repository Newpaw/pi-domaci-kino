#!/usr/bin/env python3
"""Install Domaci kino for the current desktop user."""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
APP = HOME / ".local/share/pi-tv"
FIREPLACE = HOME / ".local/share/pi-fireplace"
CONFIG = HOME / ".config"
SYSTEM_RC = Path("/etc/xdg/labwc/rc.xml")
SYSTEM_AUTOSTART = Path("/etc/xdg/labwc/autostart")
KEYS = dict(zip(("W-1", "W-2", "W-3", "W-4", "W-5", "W-6", "W-Escape", "W-BackSpace"),
                ("oneplay", "jellyfin", "netflix", "fireplace", "spotify", "youtube", "home", "close")))


def write_text(path, contents):
    draft = path.with_name(path.name + ".next")
    draft.write_text(contents, encoding="utf-8")
    if path.exists():
        draft.chmod(path.stat().st_mode & 0o777)
    draft.replace(path)


def backup(path):
    saved = path.with_name(path.name + ".before-pi-tv")
    if path.exists() and not saved.exists():
        shutil.copy2(path, saved)


def prepare_labwc():
    folder = CONFIG / "labwc"
    rc = folder / "rc.xml"
    source = rc if rc.exists() else SYSTEM_RC
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    root = ET.parse(source, parser=parser).getroot() if source.exists() else ET.Element("labwc_config")
    keyboard = root.find("keyboard")
    if keyboard is None:
        keyboard = ET.SubElement(root, "keyboard")
        ET.SubElement(keyboard, "default")
    for key, target in KEYS.items():
        command = f"{shlex.quote(str(APP / 'open'))} {target}"
        binding = keyboard.find(f"keybind[@key='{key}']")
        if binding is None:
            binding = ET.SubElement(keyboard, "keybind", {"key": key})
            ET.SubElement(binding, "action", {"name": "Execute", "command": command})
        elif not any(action.get("command") == command for action in binding.findall("action")):
            raise SystemExit(f"Existing labwc binding for {key}; resolve it in {rc} before installing.")
    alt = keyboard.find("keybind[@key='A-F4']")
    if alt is None:
        alt = ET.SubElement(keyboard, "keybind", {"key": "A-F4"})
        ET.SubElement(alt, "action", {"name": "Close"})
    command = f"{shlex.quote(str(APP / 'open'))} close-fireplace"
    if not any(action.get("command") == command for action in alt.findall("action")):
        ET.SubElement(alt, "action", {"name": "Execute", "command": command})
    ET.indent(root, space="  ")
    autostart = folder / "autostart"
    if autostart.exists():
        startup = autostart.read_text(encoding="utf-8")
    elif SYSTEM_AUTOSTART.is_file():
        startup = "#!/bin/sh\n(. /etc/xdg/labwc/autostart) &\n"
    else:
        startup = "#!/bin/sh\n"
    if "# BEGIN pi-tv" not in startup:
        command = shlex.quote(str(APP / "open"))
        startup = f"{startup.rstrip()}\n\n# BEGIN pi-tv\n{command} home &\n# END pi-tv\n"
    return rc, ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n", autostart, startup


def install():
    rc, config, autostart, startup = prepare_labwc()
    destinations = {
        APP: ROOT / "app",
        FIREPLACE: ROOT / "fireplace",
        CONFIG / "systemd/user": ROOT / "systemd",
    }
    for destination, source in destinations.items():
        destination.mkdir(parents=True, exist_ok=True)
        for file in source.iterdir():
            if file.is_file():
                shutil.copy2(file, destination / file.name)
    (APP / "open").chmod(0o700)
    settings = CONFIG / "pi-tv/config.toml"
    settings.parent.mkdir(parents=True, exist_ok=True)
    if not settings.exists():
        shutil.copy2(ROOT / "config.example.toml", settings)
    rc.parent.mkdir(parents=True, exist_ok=True)
    for path, content in ((rc, config), (autostart, startup)):
        backup(path)
        write_text(path, content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files-only", action="store_true", help="Skip systemd commands")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run as the regular Raspberry Pi desktop user.")
    install()
    if not args.files_only:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", "pi-tv-health.timer"], check=True)
    print(f"Installed. Set the Jellyfin URL in {CONFIG / 'pi-tv/config.toml'}, then sign out and back in.")


if __name__ == "__main__":
    main()
