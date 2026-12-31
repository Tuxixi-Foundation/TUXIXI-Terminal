import ctypes
import datetime
import gc
import json
import os
import sys
import tempfile
import gi

gi.require_version("GLib", "2.0")
gi.require_version("GObject", "2.0")
from gi.repository import GLib, GObject
from themes import THEME_NAMES, BLUR_MODES

APP_VERSION = "2.4.1"

CURSOR_SHAPES = ("block", "ibeam", "underline")
TAB_STYLES = ("minimal", "classic")
SNOW_MODES = ("auto", "on", "off")

_SOUTHERN_TZ_PREFIXES = (
    "Australia/",
    "Antarctica/",
    "Pacific/Auckland",
    "Pacific/Chatham",
    "Pacific/Fiji",
    "Africa/Johannesburg",
    "Africa/Windhoek",
    "Africa/Harare",
    "Africa/Maputo",
    "Africa/Gaborone",
    "America/Argentina/",
    "America/Buenos_Aires",
    "America/Sao_Paulo",
    "America/Santiago",
    "America/Montevideo",
    "America/Asuncion",
    "America/La_Paz",
    "America/Lima",
)


def is_local_winter():
    """Return True if the current local date is in winter for the system's hemisphere."""
    tz_name = os.environ.get("TZ", "").lstrip(":")
    if not tz_name:
        try:
            real = os.path.realpath("/etc/localtime")
            if "zoneinfo/" in real:
                tz_name = real.split("zoneinfo/", 1)[1]
        except OSError:
            tz_name = ""
    southern = any(tz_name.startswith(prefix) for prefix in _SOUTHERN_TZ_PREFIXES)
    month = datetime.date.today().month
    return month in (6, 7, 8) if southern else month in (12, 1, 2)


def is_snow_active(snow_mode):
    if snow_mode == "on" or snow_mode is True:
        return True
    if snow_mode == "off" or snow_mode is False:
        return False
    return is_local_winter()

DEFAULT_SETTINGS = {
    "font": "Monospace",
    "font_size": 11,
    "line_height": 1.0,  # VTE cell height scale (1.00..1.30)
    "theme": "Alacritty Dark",
    "transparent": False,
    "blur_mode": "off",  # "off" | "static" | "smoky"
    "text_color": "",  # "" = use theme's own text color
    "blur_text_color": "",  # "" = default white (#F8FAFC)
    "lock_text_color": False,  # True = keep text color across all themes
    "cursor_shape": "block",  # "block" | "ibeam" | "underline"
    "cursor_blink": True,  # True = system blink, False = off (0% idle CPU)
    "padding": 6,  # inner terminal padding in pixels (0..24)
    "theme_opacity": 1.0,  # normal theme background opacity (0.35..1.00)
    "opacity": 0.52,  # glass transparency opacity (0.35..1.00)
    "smoky_opacity": 0.80,  # smoky blur opacity (0.35..1.00)
    "smoky_darkness": 50,  # smoky background darkness (0=light .. 100=deep dark)
    "gpu_acceleration": False,  # True = GTK4 GPU (ngl/vulkan), False = Cairo (low RAM)
    "tab_style": "minimal",  # "minimal" (Ghostty-style) | "classic" (compact left-aligned)
    "window_width": 840,
    "window_height": 520,
    "snow_mode": "auto",  # "auto" (local winter) | "on" | "off"
    "snow_fall": True,  # True = gentle falling snow in bottom strip, False = static (0% CPU)
    "check_updates": True,  # True = background check once per 24h via manifest.json
    "dismissed_update_version": "",  # Version dismissed by the user in the update bar
}

PREFERRED_MONO_FONTS = (
    "Monospace",
    "JetBrains Mono",
    "JetBrainsMono Nerd Font",
    "JetBrainsMono Nerd Font Mono",
    "Fira Code",
    "FiraCode Nerd Font",
    "Cascadia Code",
    "Cascadia Code NF",
    "Cascadia Mono",
    "Hack",
    "Hack Nerd Font",
    "MesloLGS Nerd Font",
    "MesloLGM Nerd Font",
    "Ubuntu Mono",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Noto Sans Mono",
    "Source Code Pro",
    "IBM Plex Mono",
    "Iosevka",
    "Roboto Mono",
    "Adwaita Mono",
    "FantasqueSansM Nerd Font",
    "Inconsolata",
    "Consolas",
    "Courier New",
)

FALLBACK_MONO_FONTS = (
    "Monospace",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Ubuntu Mono",
    "Noto Sans Mono",
    "Hack",
    "Fira Code",
    "JetBrains Mono",
    "Cascadia Code",
)

_FONT_CACHE = {}
_LIBC = None


def trim_memory():
    """Return freed Python/glibc heap memory back to the OS."""
    global _LIBC
    gc.collect()
    try:
        if _LIBC is None:
            _LIBC = ctypes.CDLL("libc.so.6")
        _LIBC.malloc_trim(0)
    except Exception:
        pass


def get_available_fonts(monospace_only=True, current_font=None):
    """Discover installed fonts via PangoCairo with caching and preferred coding fonts first."""
    cache_key = bool(monospace_only)
    if cache_key in _FONT_CACHE:
        ordered = list(_FONT_CACHE[cache_key])
        if isinstance(current_font, str) and current_font.strip():
            clean_cur = current_font.strip()
            if not any(f.casefold() == clean_cur.casefold() for f in ordered):
                ordered.append(clean_cur)
        return ordered

    discovered = []
    try:
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import PangoCairo

        font_map = PangoCairo.font_map_get_default()
        if font_map is not None:
            for family in font_map.list_families():
                name = family.get_name()
                if not name:
                    continue
                if monospace_only and not family.is_monospace():
                    continue
                discovered.append(name)
    except Exception:
        discovered = list(FALLBACK_MONO_FONTS)

    if not discovered:
        discovered = list(FALLBACK_MONO_FONTS)

    seen = {}
    for name in discovered:
        key = name.casefold()
        if key not in seen:
            seen[key] = name

    if "monospace" not in seen:
        seen["monospace"] = "Monospace"

    ordered = []
    used_keys = set()
    for pref in PREFERRED_MONO_FONTS:
        k = pref.casefold()
        if k in seen and k not in used_keys:
            ordered.append(seen[k])
            used_keys.add(k)

    remaining = sorted(
        (name for k, name in seen.items() if k not in used_keys),
        key=str.casefold,
    )
    ordered.extend(remaining)
    _FONT_CACHE[cache_key] = tuple(ordered)

    if isinstance(current_font, str) and current_font.strip():
        clean_cur = current_font.strip()
        if not any(f.casefold() == clean_cur.casefold() for f in ordered):
            ordered.append(clean_cur)

    return ordered


class SettingsManager(GObject.Object):
    __gsignals__ = {
        "settings-changed": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (str, object),
        ),
    }

    def __init__(self, config_path=None):
        super().__init__()
        if config_path is None:
            config_dir = os.path.join(GLib.get_user_config_dir(), "tuxixi")
            config_path = os.path.join(config_dir, "config.json")
        self.config_path = config_path
        self._save_timer_id = None
        self._data = self._load()

    def _validate_value(self, key, value):
        if key == "font":
            if isinstance(value, str) and value.strip():
                return True, value.strip()
            return False, None

        if key == "font_size":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, max(6, min(48, value))
            return False, None

        if key == "line_height":
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return True, round(max(1.0, min(1.3, float(value))), 2)
            return False, None

        if key == "theme":
            if isinstance(value, str) and value in THEME_NAMES:
                return True, value
            return False, None

        if key == "transparent":
            if isinstance(value, bool):
                return True, value
            return False, None

        if key == "blur_mode":
            if isinstance(value, str) and value in BLUR_MODES:
                return True, value
            return False, None

        if key in ("text_color", "blur_text_color"):
            if value is None or value == "":
                return True, ""
            if isinstance(value, str):
                clean = value.strip().upper()
                if len(clean) == 7 and clean.startswith("#") and all(
                    c in "0123456789ABCDEF" for c in clean[1:]
                ):
                    return True, clean
            return False, None

        if key == "lock_text_color":
            if isinstance(value, bool):
                return True, value
            return False, None

        if key == "cursor_shape":
            if isinstance(value, str) and value in CURSOR_SHAPES:
                return True, value
            return False, None

        if key == "cursor_blink":
            if isinstance(value, bool):
                return True, value
            return False, None

        if key == "padding":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, max(0, min(24, value))
            return False, None

        if key in ("theme_opacity", "opacity", "smoky_opacity"):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return True, round(max(0.35, min(1.0, float(value))), 2)
            return False, None

        if key == "smoky_darkness":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, max(0, min(100, value))
            return False, None

        if key == "gpu_acceleration":
            if isinstance(value, bool):
                return True, value
            return False, None

        if key == "tab_style":
            if isinstance(value, str) and value in TAB_STYLES:
                return True, value
            return False, None

        if key == "window_width":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, max(360, min(3840, value))
            return False, None

        if key == "window_height":
            if isinstance(value, int) and not isinstance(value, bool):
                return True, max(240, min(2160, value))
            return False, None

        if key == "snow_mode":
            if isinstance(value, bool):
                return True, ("on" if value else "off")
            if isinstance(value, str) and value in SNOW_MODES:
                return True, value
            return False, None

        if key == "snow_fall":
            if isinstance(value, bool):
                return True, value
            return False, None

        if key == "check_updates":
            if isinstance(value, bool):
                return True, value
            return False, None

        if key == "dismissed_update_version":
            if value is None:
                return True, ""
            if isinstance(value, str):
                return True, value.strip()[:32]
            return False, None

        return True, value

    def _validate(self, raw):
        if not isinstance(raw, dict):
            return DEFAULT_SETTINGS.copy()

        validated = DEFAULT_SETTINGS.copy()

        for key in (
            "font",
            "font_size",
            "line_height",
            "theme",
            "transparent",
            "blur_mode",
            "text_color",
            "blur_text_color",
            "lock_text_color",
            "cursor_shape",
            "cursor_blink",
            "padding",
            "theme_opacity",
            "opacity",
            "smoky_opacity",
            "smoky_darkness",
            "gpu_acceleration",
            "tab_style",
            "window_width",
            "window_height",
            "snow_mode",
            "snow_fall",
            "check_updates",
            "dismissed_update_version",
        ):
            if key in raw:
                ok, clean_val = self._validate_value(key, raw.get(key))
                if ok:
                    validated[key] = clean_val

        if "blur_mode" not in raw and raw.get("blur") is True:
            validated["blur_mode"] = "static"

        return validated

    def _load(self):
        if not os.path.exists(self.config_path):
            data = DEFAULT_SETTINGS.copy()
            self._atomic_save(data)
            return data
        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return self._validate(raw)
        except Exception as e:
            print(f"Warning: Failed to read config, using defaults: {e}", file=sys.stderr)
            return DEFAULT_SETTINGS.copy()

    def _atomic_save(self, data):
        config_dir = os.path.dirname(self.config_path)
        tmp_path = None
        try:
            os.makedirs(config_dir, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                dir=config_dir,
                prefix=".config.",
                suffix=".tmp",
                delete=False,
                encoding="utf-8",
            ) as tmp_file:
                tmp_path = tmp_file.name
                json.dump(data, tmp_file, indent=4)
                tmp_file.write("\n")
                tmp_file.flush()
                os.fsync(tmp_file.fileno())

            os.replace(tmp_path, self.config_path)
        except Exception as e:
            print(f"Error: The configuration could not be saved: {e}", file=sys.stderr)
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def get(self, key, default=None):
        return self._data.get(key, default)

    def _schedule_save(self):
        if self._save_timer_id is not None:
            GLib.source_remove(self._save_timer_id)
        self._save_timer_id = GLib.timeout_add(150, self._flush_scheduled_save)

    def _flush_scheduled_save(self):
        self._save_timer_id = None
        self._atomic_save(self._data)
        return False

    def flush(self):
        """Force-write any pending debounced settings to disk immediately."""
        if self._save_timer_id is not None:
            GLib.source_remove(self._save_timer_id)
            self._save_timer_id = None
            self._atomic_save(self._data)

    def set(self, key, value, force=False):
        ok, clean_val = self._validate_value(key, value)
        if not ok:
            return False
        if not force and self._data.get(key) == clean_val:
            return False
        self._data[key] = clean_val
        reset_text_color = False
        if (
            key == "theme"
            and self._data.get("text_color")
            and not self._data.get("lock_text_color", False)
        ):
            self._data["text_color"] = ""
            reset_text_color = True
        if key in ("theme_opacity", "opacity", "smoky_opacity", "smoky_darkness"):
            self._schedule_save()
        else:
            if self._save_timer_id is not None:
                GLib.source_remove(self._save_timer_id)
                self._save_timer_id = None
            self._atomic_save(self._data)
        self.emit("settings-changed", key, clean_val)
        if reset_text_color:
            self.emit("settings-changed", "text_color", "")
        return True

    def change_font_size(self, delta):
        current = self.get("font_size", DEFAULT_SETTINGS["font_size"])
        new_size = max(6, min(48, current + delta))
        self.set("font_size", new_size)

    def reset_font_size(self):
        self.set("font_size", DEFAULT_SETTINGS["font_size"])

    def cycle_font(self, fonts=None):
        current = self.get("font", DEFAULT_SETTINGS["font"])
        font_list = list(fonts) if fonts else get_available_fonts(
            monospace_only=True, current_font=current
        )
        if not font_list:
            return current
        try:
            index = next(
                i for i, name in enumerate(font_list)
                if name.casefold() == current.casefold()
            )
            next_index = (index + 1) % len(font_list)
        except StopIteration:
            next_index = 0
        next_font = font_list[next_index]
        self.set("font", next_font)
        return next_font

    def cycle_theme(self):
        current = self.get("theme", "Alacritty Dark")
        try:
            index = THEME_NAMES.index(current)
            next_index = (index + 1) % len(THEME_NAMES)
        except ValueError:
            next_index = 0
        self.set("theme", THEME_NAMES[next_index])

    def toggle_transparency(self):
        current = bool(self.get("transparent", False))
        new_state = not current
        if new_state and float(self.get("opacity", DEFAULT_SETTINGS["opacity"])) >= 0.99:
            self.set("opacity", DEFAULT_SETTINGS["opacity"])
        self.set("transparent", new_state)

    def cycle_blur_mode(self):
        """off -> static -> smoky -> off"""
        current = self.get("blur_mode", "off")
        try:
            index = BLUR_MODES.index(current)
            next_index = (index + 1) % len(BLUR_MODES)
        except ValueError:
            next_index = 0
        self.set("blur_mode", BLUR_MODES[next_index])
