a# TUXIXI Terminal

A customizable Linux terminal emulator built with Python 3, GTK4, and VTE.

![Python](https://img.shields.io/badge/Python-3-3776AB)
![GTK4](https://img.shields.io/badge/GTK4-VTE%203.91-007ec6)
![Platform](https://img.shields.io/badge/Platform-Linux-4c1)
![License](https://img.shields.io/badge/License-GPL--3.0-dfb317)
![Version](https://img.shields.io/badge/Version-2.4.1-7c3aed)

## Features

- Works with your real system shell (Bash, Zsh, Fish) with proper terminal identity (`TERM_PROGRAM=tuxixi`, `COLORTERM=truecolor`, native `tuxixi` process name for `fastfetch`)
- Ghostty-style `Minimal` tab bar (hides tabs when only one is open, divides width equally on 2+ tabs) with a live `Minimal` / `Classic` switch in `Appearance → Terminal`
- Recursive split panes (side-by-side and top/bottom) with keyboard navigation (`Ctrl + Shift + Arrows`), keyboard resizing (`Ctrl + Alt + Arrows`), and clean shell termination (`SIGHUP`)
- Active process close protection — prompts before closing a pane, tab, or window while a foreground command is still running (closes immediately when the shell is idle)
- `Ctrl + Click` and right-click (`Open Link` / `Copy Link`) for URLs and OSC 8 hyperlinks
- Drag & Drop file/folder paths from any Linux file manager (Dolphin, Nautilus, Thunar, etc.) into the terminal
- `Ctrl + Mouse Scroll` font zoom, `10,000`-line scrollback history, and automatic window size memory across sessions
- Minimalist right-click context menu (`Open Link`, `Copy Link`, `Copy`, `Paste`, `New Tab`, `Split Right`, `Split Down`, `Clear`, `Appearance`)
- Minimalist Appearance Studio (`Themes`, `Fonts`, `Terminal`, `Custom`) with searchable system font picker (`Mono` / `All`), adjustable line height (`1.00–1.30`), cursor shape & blink controls (`Block` / `Beam` / `Line`), inner padding (`0–24 px`), tab style, optional GTK4 GPU acceleration, live preview, custom user themes (`~/.config/tuxixi/themes.json`), and 16-color ANSI palettes
- Independent text color customization with a `Keep` option across all themes, plus separate text colors for Blur/Glass modes
- Independent theme opacity, Glass transparency mode, and dual Blur modes (pre-blurred Static wallpaper blur & customizable Smoky matte with darkness slider)
- Optimized low-memory GTK4 / VTE footprint with instant startup, automatic memory trimming, and lazy resource loading
- CLI flags for file managers and scripts (`-d` / `--working-directory` and `-e` / `--command`)
- Crisp transparent vector SVG icon (`tuxixi.svg`)
- 19 built-in themes with live multi-window synchronization
- Official package repositories for Arch (`pacman`), Debian/Ubuntu (`apt`), and Fedora (`dnf`), plus manifest-verified transactional updater (`tuxixi update`) with SHA-256 checks and automatic rollback
- Built-in `tuxixi` CLI utility isolated to TUXIXI sessions
- X11 and Wayland support (including Hyprland, Sway, KDE, GNOME, XFCE, LXQt)

## Installation

### Arch Linux (pacman)

```bash
curl -fsSL https://tuxixi-project.github.io/tuxixi-repo/tuxixi.asc | sudo pacman-key --add -
sudo pacman-key --lsign-key 6837F2E5B5B8A494F8BD6432ED66FD53AD903375

sudo tee -a /etc/pacman.conf <<'EOF'

[tuxixi]
SigLevel = Required DatabaseRequired
Server = https://tuxixi-project.github.io/tuxixi-repo/
EOF

sudo pacman -Sy tuxixi-terminal
```

### Debian / Ubuntu (apt)

```bash
sudo mkdir -p /usr/share/keyrings
curl -fsSL https://tuxixi-project.github.io/tuxixi-repo/tuxixi.gpg | sudo tee /usr/share/keyrings/tuxixi.gpg > /dev/null
echo "deb [signed-by=/usr/share/keyrings/tuxixi.gpg] https://tuxixi-project.github.io/tuxixi-repo/apt/ ./" | sudo tee /etc/apt/sources.list.d/tuxixi.list
sudo apt update && sudo apt install tuxixi-terminal
```

### Fedora (dnf)

```bash
sudo tee /etc/yum.repos.d/tuxixi.repo <<'EOF'
[tuxixi]
name=TUXIXI Terminal Repository
baseurl=https://tuxixi-project.github.io/tuxixi-repo/rpm/
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=https://tuxixi-project.github.io/tuxixi-repo/tuxixi.asc
EOF

sudo dnf install tuxixi-terminal
```

### Migrating Existing Repo Users to GPG Verification

All repositories (`pacman`, `apt`, `dnf`) are now GPG-signed (`6837F2E5B5B8A494F8BD6432ED66FD53AD903375`):

- **Arch Linux (required before `pacman -Syu`):** Run the two `pacman-key` commands from the Arch section above once, and optionally set `SigLevel = Required DatabaseRequired` in `/etc/pacman.conf`.
- **Debian / Ubuntu (recommended):** Re-run the Debian / Ubuntu commands above to replace `[trusted=yes]` with `[signed-by=/usr/share/keyrings/tuxixi.gpg]`.
- **Fedora (recommended):** Re-run the Fedora `tuxixi.repo` command above to enable `gpgcheck=1` and `repo_gpgcheck=1`.

### Quick Install (One-Line)

```bash
curl -fsSL https://raw.githubusercontent.com/Tuxixi-Foundation/TUXIXI-Terminal/main/install.sh | bash
```

### Manual / Offline Install

1. Download `tuxixi_terminal_v2.4.1.tar.gz` and `install.sh` from the Releases page into the same folder.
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
- `tuxixi --about` – About TUXIXI, version, website, and repository
- `tuxixi update` – Update files and themes (manifest-verified; for local installs)
- `tuxixi update --self` – Update TUXIXI core files
- `tuxixi update --theme` – Sync themes from repository
- `tuxixi update --check` – Check for updates without downloading
- `tuxixi update --ref <tag>` – Update from a specific branch or release tag

CLI launch flags:

- `tuxixi-terminal -d <dir>` / `--working-directory <dir>` – Open in a specific directory
- `tuxixi-terminal -e <cmd>` / `--command <cmd>` – Run a command directly

## Shortcuts

- `Ctrl + Shift + Enter` – New tab
- `Ctrl + Shift + D` – Split pane right (side by side)
- `Ctrl + Shift + E` – Split pane down (top / bottom)
- `Ctrl + Shift + Arrows` – Move focus between split panes
- `Ctrl + Alt + Arrows` – Resize split panes
- `Ctrl + Shift + W` – Close pane / tab
- `Alt + 1..9` / `Ctrl + Tab` – Switch tabs
- `Ctrl + Shift + P` – Open Appearance Studio (themes, fonts, terminal & custom)
- `Ctrl + Shift + T` – Change theme
- `Ctrl + Shift + F` – Cycle terminal font
- `Ctrl + Shift + O` – Glass mode (transparency)
- `Ctrl + Shift + B` – Blur mode (Static / Smoky / Off)
- `Ctrl + Shift + N` – New window
- `Ctrl + Shift + +` / `-` / `0` (or `Ctrl + +` / `-` / `0`, `Ctrl + Scroll`) – Increase / decrease / reset font size
- `Ctrl + Click` – Open URL or hyperlink in browser
- `Ctrl + Shift + C` / `V` – Copy / Paste

## Uninstallation

If installed via package manager:

```bash
# Arch Linux
sudo pacman -R tuxixi-terminal

# Debian / Ubuntu
sudo apt remove tuxixi-terminal

# Fedora
sudo dnf remove tuxixi-terminal
```

One-line uninstall (for local installs):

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
- Package Repository: https://github.com/Tuxixi-project/tuxixi-repo
- Email: tuxixi_team@proton.me

---

**TUXIXI Terminal 2.4.1** — *More freedom. More flexibility. More TUXIXI.*
