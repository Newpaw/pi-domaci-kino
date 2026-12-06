# Domácí kino for Raspberry Pi

A keyboard-first TV home screen for Raspberry Pi OS. The Czech interface opens Oneplay, Jellyfin, Netflix, Spotify, YouTube and a rotating ambient mode in fullscreen Chromium windows.

The launcher runs on the Pi. A Python service bound to loopback serves the menu, labwc provides global shortcuts, and Wayland is used to manage the TV windows. Media sites open in Chromium's existing `Default` profile. The menu and fireplace each have their own Chromium profile.

## Install

Requirements: Raspberry Pi OS desktop using labwc/Wayland, Chromium, Python 3.11 or newer, `curl`, and the desktop user's systemd session. The included units use the default `wayland-0` socket.

```sh
git clone https://github.com/Newpaw/pi-domaci-kino.git
cd pi-domaci-kino
python3 install.py
```

Set `jellyfin_url` in `~/.config/pi-tv/config.toml` to your own server, including its `/web/` path. Sign out and back in to load the menu and shortcuts. To open the menu from a terminal in the graphical session, run `~/.local/share/pi-tv/open home`. The installer backs up existing labwc settings before editing them.

| Shortcut | Action |
| --- | --- |
| Super + 1 / 2 / 3 | Oneplay / Jellyfin / Netflix |
| Super + 4 / 5 / 6 | Ambient mode / Spotify / YouTube |
| Super + Escape | Return to the home screen |
| Super + Backspace | Close the current service, or close the home screen |
| Arrow keys and Enter | Select and launch a tile from the home screen |

Ambient mode starts muted after ten minutes of inactivity on the home screen. It alternates between a fireplace, nature scenes and rain, starting with a different scene each time. It switches after thirty minutes of playback, at the end of a scene, or if a video fails. Site compatibility, playback resolution and DRM depend on the service and Chromium build.

## Diagnostics

- Application journal: `journalctl --user -u pi-tv.service -u pi-fireplace.service`
- Health status and events: `journalctl --user -u pi-tv-health.service`
- Local health files: `~/.local/state/pi-tv/logs/YYYY-MM-DD.jsonl`, retained for 14 days.

The health timer checks the launcher and fireplace every minute. It records application state changes, the active ambient scene, stalled playback and recovery. Playability inside third-party streaming sites requires a separate viewing test.
