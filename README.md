# TUXIXI Terminal

A lightweight, customizable Linux terminal emulator built with Python 3, GTK4, and VTE.

![Python](https://img.shields.io/badge/Python-3-3776AB)
![GTK4](https://img.shields.io/badge/GTK4-VTE%203.91-007ec6)
![Platform](https://img.shields.io/badge/Platform-Linux-4c1)
![License](https://img.shields.io/badge/License-GPL--3.0-dfb317)
![Version](https://img.shields.io/badge/Version-2.1.2-7c3aed)

## Features

- Works with your real system shell (Bash, Zsh, Fish) with proper terminal identity (`TERM_PROGRAM=tuxixi`, `COLORTERM=truecolor`, native `tuxixi` process name for `fastfetch`)
- Minimalist top tab bar with dynamic titles, hover close button, and overflow scrolling
- Recursive split panes (side-by-side and top/bottom) with keyboard navigation
- Minimalist Appearance Studio (`Themes`, `Fonts`, `Custom`) with searchable system font picker (`Mono` / `All`), live preview, custom user themes (`~/.config/tuxixi/themes.json`), and 16-color ANSI palettes
- Independent text color customization with a `Keep` option across all themes, plus separate text colors for Blur/Glass modes
- Glass transparency mode and dual Blur modes (pre-blurred Static wallpaper blur & neutral misty Smoky matte)
- Optimized low-memory GTK4 / VTE footprint with automatic memory trimming and lazy resource loading
- 19 built-in themes with live multi-window synchronization
- Manifest-verified transactional updater (`tuxixi update`) with SHA-256 checks and automatic rollback
- Built-in utilities (`tuxixi`, `ll`, `cls`) isolated to TUXIXI sessions
- X11 and Wayland support (including Hyprland, Sway, KDE, GNOME, XFCE, LXQt)

## Installation

### Quick Install (One-Line)

```bash
curl -fsSL https://raw.githubusercontent.com/Tuxixi-Foundation/TUXIXI-Terminal/main/install.sh | bash
```

### Manual / Offline Install

1. Download `tuxixi_terminal_v2.1.2.tar.gz` and `install.sh` from the Releases page into the same folder.
2. Open a terminal in that folder and run:

```bash
chmod +x install.sh
./install.sh
```

The installer detects your distro, checks dependencies (Python 3, GTK4, VTE 3.91, PyGObject), asks before installing any missing packages, and installs TUXIXI into `~/.local/opt/tuxixi`.

## Commands

Available inside TUXIXI Terminal:

- `tuxixi --help` – Show help and shortcuts
- `tuxixi --system` / `tuxixi --sys` – System status
- `tuxixi --ip` – Network and IP info
- `tuxixi --version` – Version info
- `tuxixi update` – Update files and themes (manifest-verified)
- `tuxixi update --self` – Update TUXIXI core files
- `tuxixi update --theme` – Sync themes from repository
- `tuxixi update --check` – Check for updates without downloading
- `tuxixi update --ref <tag>` – Update from a specific branch or release tag
- `ll` – Human-readable directory listing
- `cls` – Clear terminal

## Shortcuts

- `Ctrl + Shift + Enter` – New tab
- `Ctrl + Shift + D` – Split pane right (side by side)
- `Ctrl + Shift + E` – Split pane down (top / bottom)
- `Ctrl + Shift + Arrows` – Move focus between split panes
- `Ctrl + Shift + W` – Close pane / tab
- `Alt + 1..9` / `Ctrl + Tab` – Switch tabs
- `Ctrl + Shift + P` – Open Appearance Studio (themes, fonts & colors)
- `Ctrl + Shift + T` – Change theme
- `Ctrl + Shift + F` – Cycle terminal font
- `Ctrl + Shift + O` – Glass mode (transparency)
- `Ctrl + Shift + B` – Blur mode (Static / Smoky / Off)
- `Ctrl + Shift + N` – New window
- `Ctrl + Shift + +` / `-` / `0` – Increase / decrease / reset font size
- `Ctrl + Shift + C` / `V` – Copy / Paste

## Uninstallation

One-line uninstall:

```bash
curl -fsSL https://raw.githubusercontent.com/Tuxixi-Foundation/TUXIXI-Terminal/main/uninstall.sh | bash
```

Or run `uninstall.sh` locally:

```bash
chmod +x uninstall.sh
./uninstall.sh
```

Removes TUXIXI files, desktop entries, and icons without touching system packages or your shell configuration.

## Links

- Website: https://tuxixi.com.tr
- Email: tuxixi_team@proton.me

---

**TUXIXI Terminal 2.1.2** — *More freedom. More flexibility. More TUXIXI.*
