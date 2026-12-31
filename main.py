#!/usr/bin/env python3
import ctypes
import json
import os


def _configure_renderer():
    """Choose GTK4 renderer from config before Gtk is imported."""
    if "GSK_RENDERER" in os.environ:
        return
    gpu_enabled = False
    try:
        cfg_base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        cfg_path = os.path.join(cfg_base, "tuxixi", "config.json")
        if os.path.isfile(cfg_path):
            with open(cfg_path, "r", encoding="utf-8") as f:
                gpu_enabled = bool(json.load(f).get("gpu_acceleration", False))
    except Exception:
        gpu_enabled = False
    if not gpu_enabled:
        os.environ["GSK_RENDERER"] = "cairo"


_configure_renderer()

import shutil
import sys
import gi


def _set_process_name(name="tuxixi"):
    """Set the Linux kernel process name (/proc/self/comm) to 'tuxixi'."""
    try:
        libc = ctypes.CDLL("libc.so.6")
        libc.prctl(15, name.encode("utf-8")[:15], 0, 0, 0)
    except Exception:
        pass


_set_process_name("tuxixi")

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gtk, Gdk, Gio, GLib
from settings import SettingsManager, trim_memory
from themes import (
    THEMES,
    TRANSLUCENT_ALPHA,
    SMOKY_ALPHA,
    get_effective_fg_hex,
)
from ui import TuxixiWindow


class TuxixiApplication(Gtk.Application):
    def __init__(self):
        super().__init__(
            application_id="org.tuxixi.Terminal",
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        GLib.set_prgname("org.tuxixi.Terminal")
        GLib.set_application_name("TUXIXI")
        self.settings = None
        self.static_css_provider = None
        self.css_provider = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.settings = SettingsManager()
        self.settings.connect("settings-changed", self._on_settings_changed)

        display = Gdk.Display.get_default()
        self._setup_app_icon(display)

        self.static_css_provider = Gtk.CssProvider()
        self.css_provider = Gtk.CssProvider()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display,
                self.static_css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            Gtk.StyleContext.add_provider_for_display(
                display,
                self.css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
            )
        self._load_static_css()
        self._update_global_css()
        GLib.timeout_add_seconds(2, self._post_startup_trim)

    def _post_startup_trim(self):
        trim_memory()
        return False

    def _setup_app_icon(self, display):
        project_dir = os.path.dirname(os.path.abspath(__file__))
        logo_path = os.path.join(project_dir, "tuxixi.svg")

        if not os.path.isfile(logo_path):
            Gtk.Window.set_default_icon_name("utilities-terminal")
            return

        user_data = GLib.get_user_data_dir()
        base_icons_dir = os.path.join(user_data, "icons")
        scalable_dir = os.path.join(base_icons_dir, "hicolor", "scalable", "apps")
        legacy_512_dir = os.path.join(base_icons_dir, "hicolor", "512x512", "apps")

        # Clean up legacy PNG icons so desktop environments pick up the new SVG
        for legacy_dir in (base_icons_dir, legacy_512_dir):
            for old_name in ("org.tuxixi.Terminal.png", "tuxixi.png", "tuxixi-512.png"):
                old_path = os.path.join(legacy_dir, old_name)
                if os.path.isfile(old_path):
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass

        for target_dir in (base_icons_dir, scalable_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
                for icon_name in ("org.tuxixi.Terminal.svg", "tuxixi.svg"):
                    dest = os.path.join(target_dir, icon_name)
                    if not os.path.exists(dest) or os.path.getmtime(logo_path) > os.path.getmtime(dest):
                        shutil.copy2(logo_path, dest)
            except OSError:
                pass

        if display:
            icon_theme = Gtk.IconTheme.get_for_display(display)
            icon_theme.add_search_path(project_dir)
            icon_theme.add_search_path(base_icons_dir)

        Gtk.Window.set_default_icon_name("tuxixi")

    def do_activate(self):
        self.open_new_window()

    def do_command_line(self, command_line):
        args = command_line.get_arguments()[1:]
        base_cwd = command_line.get_cwd() or os.path.expanduser("~")
        target_cwd = None
        command_argv = None

        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ("-d", "--working-directory") and i + 1 < len(args):
                target_cwd = args[i + 1]
                i += 2
            elif arg.startswith("--working-directory="):
                target_cwd = arg.split("=", 1)[1]
                i += 1
            elif arg in ("-e", "--command") and i + 1 < len(args):
                command_argv = args[i + 1:]
                break
            else:
                i += 1

        if target_cwd:
            expanded = os.path.expanduser(target_cwd)
            if not os.path.isabs(expanded):
                expanded = os.path.abspath(os.path.join(base_cwd, expanded))
            target_cwd = expanded if os.path.isdir(expanded) else base_cwd
        elif os.path.isdir(base_cwd):
            target_cwd = base_cwd

        self.open_new_window(cwd=target_cwd, command_argv=command_argv)
        return 0

    def do_shutdown(self):
        if self.settings is not None:
            self.settings.flush()
        Gtk.Application.do_shutdown(self)

    def open_new_window(self, cwd=None, command_argv=None):
        window = TuxixiWindow(self, self.settings, cwd=cwd, command_argv=command_argv)
        window.set_icon_name("tuxixi")
        window.present()

    def _on_settings_changed(self, _settings, key, _value):
        if key in (
            "theme",
            "transparent",
            "blur_mode",
            "text_color",
            "blur_text_color",
            "theme_opacity",
            "opacity",
            "smoky_opacity",
            "smoky_darkness",
        ):
            self._update_global_css()

    def _load_static_css(self):
        """Load static GTK4 layout and studio styles once at startup."""
        static_css = """
        window.tuxixi-main-window scrollbar {
            background-color: transparent;
        }
        .tuxixi-pane {
            border: 1px solid transparent;
            transition: opacity 120ms ease, border-color 120ms ease;
        }
        .tuxixi-pane.tuxixi-pane-active {
            border: 1px solid alpha(#c084fc, 0.55);
            opacity: 1.0;
        }
        window.tuxixi-main-window paned > separator {
            min-width: 2px;
            min-height: 2px;
            transition: background-color 120ms ease;
        }
        window.tuxixi-main-window paned > separator:hover {
            background-color: alpha(#c084fc, 0.55);
        }
        .tuxixi-static-blur-fallback {
            background-image: linear-gradient(135deg, #111827 0%, #1e293b 50%, #0f172a 100%);
        }
        .tuxixi-tabbar {
            padding: 4px 6px;
            min-height: 28px;
        }
        .tuxixi-tab {
            background-color: transparent;
            border-radius: 6px;
            padding: 2px 8px;
            min-width: 90px;
            min-height: 24px;
            transition: background-color 120ms ease, color 120ms ease;
        }
        .tuxixi-tab.active {
            font-weight: 600;
        }
        .tuxixi-tabbar-classic .tuxixi-tab {
            min-width: 0;
            min-height: 22px;
            padding: 2px 6px 2px 10px;
            border-radius: 5px;
            border-right: none;
        }
        .tuxixi-tab-title {
            font-size: 12px;
        }
        .tuxixi-tab-close {
            background: transparent;
            border: none;
            box-shadow: none;
            border-radius: 4px;
            padding: 0;
            margin-left: 4px;
            min-width: 16px;
            min-height: 16px;
            font-size: 12px;
            transition: opacity 120ms ease, background-color 120ms ease, color 120ms ease;
        }
        .tuxixi-tab-close:hover {
            background-color: alpha(#f87171, 0.30);
            color: #f87171;
        }
        .tuxixi-tab-add {
            background: transparent;
            border: none;
            box-shadow: none;
            border-radius: 5px;
            padding: 0;
            min-width: 22px;
            min-height: 22px;
            font-size: 14px;
            font-weight: bold;
            transition: background-color 120ms ease, color 120ms ease;
        }
        .tuxixi-blur-badge {
            font-size: 11px;
            border-radius: 4px;
            padding: 1px 7px;
            margin-right: 2px;
        }
        .tuxixi-update-bar {
            background-color: alpha(#7c3aed, 0.20);
            border-bottom: 1px solid alpha(#c084fc, 0.28);
            padding: 3px 10px;
            min-height: 24px;
        }
        .tuxixi-update-label {
            font-size: 12px;
            color: #E9D5FF;
        }
        button.tuxixi-update-copy {
            background-color: alpha(#c084fc, 0.22);
            background-image: none;
            color: #F5F3FF;
            border: 1px solid alpha(#c084fc, 0.35);
            border-radius: 4px;
            padding: 1px 8px;
            font-size: 11px;
            min-height: 20px;
            box-shadow: none;
        }
        button.tuxixi-update-copy:hover {
            background-color: alpha(#c084fc, 0.36);
        }
        window.tuxixi-studio, window.tuxixi-studio.background {
            background-color: #18181B;
            color: #E4E4E7;
        }
        window.tuxixi-studio headerbar {
            background-color: #18181B;
            background-image: none;
            color: #F4F4F5;
            border-bottom: 1px solid alpha(#FFFFFF, 0.08);
            box-shadow: none;
            min-height: 36px;
        }
        .tuxixi-seg-bar {
            border-bottom: 1px solid alpha(#FFFFFF, 0.08);
            padding-bottom: 6px;
        }
        button.tuxixi-seg-btn {
            background: transparent;
            background-image: none;
            border: none;
            box-shadow: none;
            color: #71717A;
            border-radius: 6px;
            padding: 5px 10px;
            font-size: 13px;
            font-weight: 500;
        }
        button.tuxixi-seg-btn:hover {
            color: #E4E4E7;
            background-color: alpha(#FFFFFF, 0.04);
        }
        button.tuxixi-seg-btn.active {
            background-color: #27272A;
            color: #FAFAFA;
            font-weight: 600;
        }
        entry.tuxixi-studio-input, .tuxixi-studio-search {
            background-color: #202024;
            background-image: none;
            color: #F4F4F5;
            border: 1px solid alpha(#FFFFFF, 0.09);
            border-radius: 6px;
            padding: 5px 9px;
            box-shadow: none;
        }
        entry.tuxixi-studio-input:focus-within, .tuxixi-studio-search:focus-within {
            border-color: alpha(#FFFFFF, 0.28);
        }
        .tuxixi-studio-list-frame {
            background-color: #1D1D21;
            border: 1px solid alpha(#FFFFFF, 0.07);
            border-radius: 7px;
        }
        .tuxixi-setting-row {
            background-color: #1D1D21;
            border: 1px solid alpha(#FFFFFF, 0.07);
            border-radius: 7px;
            padding: 9px 12px;
        }
        .tuxixi-setting-sub {
            color: #71717A;
            font-size: 11px;
        }
        list.tuxixi-studio-list {
            background-color: transparent;
            padding: 3px;
        }
        list.tuxixi-studio-list > row {
            background-color: transparent;
            border-radius: 5px;
            padding: 6px 9px;
            margin: 1px 0;
        }
        list.tuxixi-studio-list > row:hover {
            background-color: alpha(#FFFFFF, 0.05);
        }
        list.tuxixi-studio-list > row.active-item {
            background-color: #2C2C31;
        }
        .tuxixi-row-title {
            color: #E4E4E7;
            font-size: 13px;
        }
        .tuxixi-row-sample {
            color: #A1A1AA;
            font-size: 12px;
        }
        .tuxixi-row-check {
            color: #FAFAFA;
            font-size: 12px;
            min-width: 14px;
        }
        .tuxixi-swatch-pill {
            border-radius: 4px;
            font-family: Monospace;
            font-size: 11px;
        }
        .tuxixi-custom-badge {
            color: #A1A1AA;
            font-size: 11px;
        }
        button.tuxixi-pill-btn {
            background-color: #242429;
            background-image: none;
            color: #D4D4D8;
            border: 1px solid alpha(#FFFFFF, 0.08);
            border-radius: 6px;
            padding: 4px 10px;
            font-size: 12px;
            box-shadow: none;
            min-height: 26px;
        }
        button.tuxixi-pill-btn:hover {
            background-color: #2E2E34;
            color: #FAFAFA;
        }
        button.tuxixi-pill-btn.active {
            background-color: #34343B;
            border-color: alpha(#FFFFFF, 0.18);
            color: #FAFAFA;
            font-weight: 600;
        }
        .tuxixi-size-badge {
            font-family: Monospace;
            font-size: 12px;
            color: #F4F4F5;
            min-width: 40px;
        }
        .tuxixi-studio-heading {
            font-weight: 500;
            font-size: 12px;
            color: #A1A1AA;
        }
        .tuxixi-studio-hex {
            font-family: Monospace;
            font-size: 12px;
            color: #A1A1AA;
        }
        button.tuxixi-studio-save {
            background-color: #E4E4E7;
            background-image: none;
            color: #18181B;
            border: none;
            font-weight: 600;
            font-size: 12px;
            padding: 6px 14px;
            border-radius: 6px;
            box-shadow: none;
        }
        button.tuxixi-studio-save:hover {
            background-color: #FFFFFF;
        }
        button.tuxixi-studio-delete {
            background-color: transparent;
            background-image: none;
            border: 1px solid alpha(#FFFFFF, 0.12);
            padding: 6px 12px;
            border-radius: 6px;
            font-size: 12px;
            color: #F87171;
            box-shadow: none;
        }
        button.tuxixi-studio-delete:hover {
            background-color: alpha(#F87171, 0.12);
        }
        button.tuxixi-studio-delete:disabled {
            opacity: 0.35;
        }
        .tuxixi-studio-status {
            font-size: 11px;
            color: #71717A;
            min-height: 14px;
        }
        popover.tuxixi-context-menu > contents {
            background-color: #18181B;
            border: 1px solid alpha(#FFFFFF, 0.10);
            border-radius: 7px;
            padding: 4px;
            box-shadow: 0 6px 18px alpha(#000000, 0.45);
        }
        button.tuxixi-menu-item {
            background: transparent;
            background-image: none;
            border: none;
            box-shadow: none;
            color: #E4E4E7;
            border-radius: 5px;
            padding: 5px 12px;
            min-width: 130px;
            font-size: 12px;
            font-weight: 400;
        }
        button.tuxixi-menu-item:hover {
            background-color: #27272A;
            color: #FAFAFA;
        }
        button.tuxixi-menu-item:disabled {
            color: #52525B;
        }
        separator.tuxixi-menu-sep {
            background-color: alpha(#FFFFFF, 0.08);
            min-height: 1px;
            margin: 3px 4px;
        }
        """
        if self.static_css_provider:
            if hasattr(self.static_css_provider, "load_from_string"):
                self.static_css_provider.load_from_string(static_css)
            else:
                self.static_css_provider.load_from_data(static_css.encode("utf-8"))

    def _update_global_css(self):
        """Dynamically update only theme, blur, and transparency colors."""
        theme_name = self.settings.get("theme", "Alacritty Dark")
        transparent = bool(self.settings.get("transparent", False))
        blur_mode = self.settings.get("blur_mode", "off")
        text_color = self.settings.get("text_color", "")
        blur_text_color = self.settings.get("blur_text_color", "")
        opacity = float(self.settings.get("opacity", TRANSLUCENT_ALPHA))
        bg_hex, _fg_hex = THEMES.get(theme_name, THEMES["Alacritty Dark"])
        text_hex = get_effective_fg_hex(
            theme_name,
            transparent=transparent,
            blur_mode=blur_mode,
            text_color=text_color,
            blur_text_color=blur_text_color,
        )

        if blur_mode == "static":
            win_bg = "#0D1117"
            win_image = "none"
            tabbar_bg = "alpha(#080B10, 0.32)"
            term_bg = "transparent"
        elif blur_mode == "smoky":
            smoky_alpha = round(
                max(0.35, min(1.0, float(self.settings.get("smoky_opacity", 0.80)))),
                2,
            )
            darkness = max(0, min(100, int(self.settings.get("smoky_darkness", 50))))
            # Interpolate #4C566A (0) -> #2E3440 (50, default) -> #101318 (100)
            if darkness <= 50:
                u = darkness / 50.0
                r = int(round(0x4C + (0x2E - 0x4C) * u))
                g = int(round(0x56 + (0x34 - 0x56) * u))
                b = int(round(0x6A + (0x40 - 0x6A) * u))
            else:
                u = (darkness - 50) / 50.0
                r = int(round(0x2E + (0x10 - 0x2E) * u))
                g = int(round(0x34 + (0x13 - 0x34) * u))
                b = int(round(0x40 + (0x18 - 0x40) * u))
            smoky_hex = f"#{r:02X}{g:02X}{b:02X}"
            win_bg = f"alpha({smoky_hex}, {smoky_alpha})"
            win_image = "none"
            tabbar_bg = f"alpha({smoky_hex}, {smoky_alpha})"
            term_bg = "transparent"
        elif transparent:
            win_bg = f"alpha(#000000, {round(max(0.35, min(1.0, opacity)), 2)})"
            win_image = "none"
            tabbar_bg = "transparent"
            term_bg = "transparent"
        else:
            theme_alpha = round(
                max(0.35, min(1.0, float(self.settings.get("theme_opacity", 1.0)))), 2
            )
            if theme_alpha < 0.995:
                win_bg = f"alpha({bg_hex}, {theme_alpha})"
                tabbar_bg = f"alpha({bg_hex}, {theme_alpha})"
                term_bg = "transparent"
            else:
                win_bg = bg_hex
                tabbar_bg = bg_hex
                term_bg = bg_hex
            win_image = "none"

        css = f"""
        window.tuxixi-main-window, window.tuxixi-main-window.background {{
            background-color: {win_bg};
            background-image: {win_image};
            padding: 0;
            margin: 0;
        }}
        window.tuxixi-main-window vte-terminal {{
            background-color: {term_bg};
        }}
        .tuxixi-pane.tuxixi-pane-inactive {{
            border: 1px solid alpha({text_hex}, 0.08);
            opacity: 0.84;
        }}
        window.tuxixi-main-window paned > separator {{
            background-color: alpha({text_hex}, 0.16);
        }}
        .tuxixi-tabbar {{
            background-color: {tabbar_bg};
            border-bottom: 1px solid alpha({text_hex}, 0.14);
        }}
        .tuxixi-tabbar.tuxixi-tabbar-single {{
            border-bottom-color: transparent;
        }}
        .tuxixi-tab {{
            color: alpha({text_hex}, 0.60);
        }}
        .tuxixi-tab:not(.active):not(.tuxixi-tab-last) {{
            border-right: 1px solid alpha({text_hex}, 0.10);
            border-radius: 0;
        }}
        .tuxixi-tab:hover {{
            background-color: alpha({text_hex}, 0.08);
            color: {text_hex};
            border-radius: 6px;
        }}
        .tuxixi-tab.active {{
            background-color: alpha({text_hex}, 0.14);
            color: {text_hex};
            border-radius: 6px;
        }}
        .tuxixi-tab-close {{
            color: alpha({text_hex}, 0.75);
        }}
        .tuxixi-tab-add {{
            color: alpha({text_hex}, 0.70);
        }}
        .tuxixi-tab-add:hover {{
            background-color: alpha({text_hex}, 0.14);
            color: {text_hex};
        }}
        .tuxixi-blur-badge {{
            color: alpha({text_hex}, 0.80);
            background-color: alpha({text_hex}, 0.12);
        }}
        """
        if self.css_provider:
            if hasattr(self.css_provider, "load_from_string"):
                self.css_provider.load_from_string(css)
            else:
                self.css_provider.load_from_data(css.encode("utf-8"))


if __name__ == "__main__":
    cli_args = sys.argv[1:]
    has_exec_flag = "-e" in cli_args or "--command" in cli_args
    if not has_exec_flag and any(a in ("-v", "--version") for a in cli_args):
        from settings import APP_VERSION
        print(f"TUXIXI Terminal v{APP_VERSION}")
        sys.exit(0)
    if not has_exec_flag and any(a in ("-h", "--help") for a in cli_args):
        from settings import APP_VERSION
        print(
            f"TUXIXI Terminal v{APP_VERSION}\n\n"
            "Usage: tuxixi-terminal [OPTIONS]\n\n"
            "Options:\n"
            "  -d, --working-directory DIR  Open terminal in DIR\n"
            "  -e, --command CMD [ARGS...]  Execute command directly\n"
            "  -v, --version                Print version and exit\n"
            "  -h, --help                   Show this help and exit"
        )
        sys.exit(0)
    app = TuxixiApplication()
    sys.exit(app.run(sys.argv))
