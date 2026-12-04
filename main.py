#!/usr/bin/env python3
import ctypes
import os
os.environ.setdefault("GSK_RENDERER", "cairo")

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
from gi.repository import Gtk, Gdk, GLib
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
        super().__init__(application_id="org.tuxixi.Terminal")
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
        logo_path = os.path.join(project_dir, "tuxixi-512.png")

        if not os.path.isfile(logo_path):
            Gtk.Window.set_default_icon_name("utilities-terminal")
            return

        user_data = GLib.get_user_data_dir()
        base_icons_dir = os.path.join(user_data, "icons")
        hicolor_512_dir = os.path.join(base_icons_dir, "hicolor", "512x512", "apps")

        for target_dir in (base_icons_dir, hicolor_512_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
                for icon_name in ("org.tuxixi.Terminal.png", "tuxixi.png", "tuxixi-512.png"):
                    dest = os.path.join(target_dir, icon_name)
                    if not os.path.exists(dest):
                        shutil.copy2(logo_path, dest)
            except OSError:
                pass

        if display:
            icon_theme = Gtk.IconTheme.get_for_display(display)
            icon_theme.add_search_path(project_dir)
            icon_theme.add_search_path(base_icons_dir)

        Gtk.Window.set_default_icon_name("tuxixi-512")

    def do_activate(self):
        self.open_new_window()

    def open_new_window(self, cwd=None):
        window = TuxixiWindow(self, self.settings, cwd=cwd)
        window.set_icon_name("tuxixi-512")
        window.present()

    def _on_settings_changed(self, _settings, key, _value):
        if key in (
            "theme",
            "transparent",
            "blur_mode",
            "text_color",
            "blur_text_color",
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
            padding: 3px 6px;
            min-height: 26px;
        }
        .tuxixi-tab {
            background-color: transparent;
            border-radius: 5px;
            padding: 2px 6px 2px 10px;
            min-height: 22px;
            transition: background-color 120ms ease, color 120ms ease;
        }
        .tuxixi-tab.active {
            font-weight: 600;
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
        """
        if self.static_css_provider:
            self.static_css_provider.load_from_string(static_css)

    def _update_global_css(self):
        """Dynamically update only theme, blur, and transparency colors."""
        theme_name = self.settings.get("theme", "Alacritty Dark")
        transparent = bool(self.settings.get("transparent", False))
        blur_mode = self.settings.get("blur_mode", "off")
        text_color = self.settings.get("text_color", "")
        blur_text_color = self.settings.get("blur_text_color", "")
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
            win_bg = f"alpha(#363A42, {SMOKY_ALPHA})"
            win_image = (
                "linear-gradient(135deg, "
                "alpha(#E2E8F0, 0.08) 0%, "
                "alpha(#94A3B8, 0.05) 50%, "
                "alpha(#CBD5E1, 0.07) 100%)"
            )
            tabbar_bg = "alpha(#2C3038, 0.72)"
            term_bg = "transparent"
        elif transparent:
            win_bg = f"alpha(#000000, {TRANSLUCENT_ALPHA})"
            win_image = "none"
            tabbar_bg = "transparent"
            term_bg = "transparent"
        else:
            win_bg = bg_hex
            win_image = "none"
            tabbar_bg = bg_hex
            term_bg = bg_hex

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
        .tuxixi-tab {{
            color: alpha({text_hex}, 0.65);
        }}
        .tuxixi-tab:hover {{
            background-color: alpha({text_hex}, 0.10);
            color: {text_hex};
        }}
        .tuxixi-tab.active {{
            background-color: alpha({text_hex}, 0.16);
            color: {text_hex};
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
            self.css_provider.load_from_string(css)


if __name__ == "__main__":
    app = TuxixiApplication()
    sys.exit(app.run(sys.argv))
