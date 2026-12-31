import os
import pwd
import shlex
import signal
import stat
import sys
import urllib.parse
import gi

gi.require_version("Vte", "3.91")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")

from gi.repository import Vte, GLib, Gio, GObject, Pango, Gdk, Gtk
from settings import APP_VERSION
from themes import get_colors, get_palette

MANAGED_BINARIES = ("tuxixi",)
PCRE2_MULTILINE = 0x00000400
URL_REGEX_PATTERN = r"(?:https?|ftp)://[^\s<>\"'`)\]]+|www\.[^\s<>\"'`)\]]+"

CURSOR_SHAPE_MAP = {
    "block": Vte.CursorShape.BLOCK,
    "ibeam": Vte.CursorShape.IBEAM,
    "underline": Vte.CursorShape.UNDERLINE,
}

ALT_NUMBER_KEYS = {
    Gdk.KEY_1: 0,
    Gdk.KEY_2: 1,
    Gdk.KEY_3: 2,
    Gdk.KEY_4: 3,
    Gdk.KEY_5: 4,
    Gdk.KEY_6: 5,
    Gdk.KEY_7: 6,
    Gdk.KEY_8: 7,
    Gdk.KEY_9: 8,
    Gdk.KEY_KP_1: 0,
    Gdk.KEY_KP_2: 1,
    Gdk.KEY_KP_3: 2,
    Gdk.KEY_KP_4: 3,
    Gdk.KEY_KP_5: 4,
    Gdk.KEY_KP_6: 5,
    Gdk.KEY_KP_7: 6,
    Gdk.KEY_KP_8: 7,
    Gdk.KEY_KP_9: 8,
}


class TuxixiTerminal(Gtk.Box):
    __gsignals__ = {
        "request-new-window": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (str,),
        ),
        "request-new-tab": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (),
        ),
        "request-close-tab": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (),
        ),
        "request-split": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (str,),
        ),
        "request-focus-pane": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (str,),
        ),
        "request-resize-pane": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (str,),
        ),
        "pane-focused": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (),
        ),
        "request-switch-tab": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (int,),
        ),
        "request-select-tab-index": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (int,),
        ),
        "request-theme-studio": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (),
        ),
        "title-changed": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (str,),
        ),
        "session-closed": (
            GObject.SignalFlags.RUN_LAST,
            None,
            (int,),
        ),
    }

    def __init__(self, settings_manager, initial_cwd=None, command_argv=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add_css_class("tuxixi-pane")
        self.settings = settings_manager
        self.initial_cwd = initial_cwd or os.path.expanduser("~")
        self.command_argv = list(command_argv) if command_argv else None
        self._banner_proc = None
        self._cancellable = Gio.Cancellable()
        self._child_pid = None
        self._closed = False
        self._settings_handler_id = None
        self._context_menu = None
        self._copy_menu_btn = None
        self._open_link_btn = None
        self._copy_link_btn = None
        self._link_menu_sep = None
        self._context_url = None

        self.vte = Vte.Terminal()
        self.vte.set_hexpand(True)
        self.vte.set_vexpand(True)
        self.vte.set_scrollback_lines(10000)
        self.vte.set_audible_bell(False)
        self.vte.set_allow_hyperlink(True)
        self._setup_url_matching()
        self.append(self.vte)

        key_controller = Gtk.EventControllerKey()
        key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_controller.connect("key-pressed", self._on_key_pressed)
        self.vte.add_controller(key_controller)

        focus_controller = Gtk.EventControllerFocus()
        focus_controller.connect("enter", self._on_focus_enter)
        self.vte.add_controller(focus_controller)

        lclick = Gtk.GestureClick()
        lclick.set_button(1)
        lclick.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        lclick.connect("pressed", self._on_left_click)
        self.vte.add_controller(lclick)

        rclick = Gtk.GestureClick()
        rclick.set_button(3)
        rclick.connect("pressed", self._on_right_click)
        self.vte.add_controller(rclick)

        scroll_zoom = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll_zoom.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        scroll_zoom.connect("scroll", self._on_scroll_zoom)
        self.vte.add_controller(scroll_zoom)

        drop_target = Gtk.DropTarget.new(
            GObject.TYPE_NONE,
            Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK,
        )
        drop_target.set_gtypes([Gdk.FileList, Gio.File, GObject.TYPE_STRING])
        drop_target.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        drop_target.connect("enter", lambda _t, _x, _y: Gdk.DragAction.COPY)
        drop_target.connect("drop", self._on_file_drop)
        self.vte.add_controller(drop_target)

        self.vte.connect("child-exited", self._on_child_exited)
        self.vte.connect("window-title-changed", self._on_vte_title_changed)
        self.vte.connect("current-directory-uri-changed", self._on_vte_title_changed)

        self._settings_handler_id = self.settings.connect(
            "settings-changed", self._on_settings_changed
        )
        self.connect("destroy", self._on_destroy)

        self._apply_font()
        self._apply_cursor()
        self._apply_padding()
        self._apply_theme()
        self._start_session()

    def _setup_url_matching(self):
        try:
            regex = Vte.Regex.new_for_match(URL_REGEX_PATTERN, -1, PCRE2_MULTILINE)
            tag = self.vte.match_add_regex(regex, 0)
            self.vte.match_set_cursor_name(tag, "pointer")
        except Exception:
            pass

    def _get_url_at(self, x, y):
        try:
            hyperlink = self.vte.check_hyperlink_at(x, y)
            if hyperlink:
                return hyperlink
        except Exception:
            pass
        try:
            result = self.vte.check_match_at(x, y)
            match = result[0] if isinstance(result, tuple) else result
            if match:
                url = str(match).rstrip(".,;:!?'\"")
                if url.startswith("www."):
                    url = "https://" + url
                return url
        except Exception:
            pass
        return None

    def _on_left_click(self, gesture, n_press, x, y):
        if self._closed or n_press != 1:
            return
        state = gesture.get_current_event_state()
        if not (state & Gdk.ModifierType.CONTROL_MASK):
            return
        url = self._get_url_at(x, y)
        if not url:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception:
            pass

    def _on_scroll_zoom(self, controller, _dx, dy):
        if self._closed:
            return False
        state = controller.get_current_event_state()
        if not (state & Gdk.ModifierType.CONTROL_MASK):
            return False
        if dy < 0:
            self.settings.change_font_size(1)
            return True
        if dy > 0:
            self.settings.change_font_size(-1)
            return True
        return False

    def _on_file_drop(self, _target, value, _x, _y):
        if self._closed or value is None:
            return False
        paths = []
        if isinstance(value, Gdk.FileList):
            for gfile in value.get_files():
                p = gfile.get_path()
                if p:
                    paths.append(p)
        elif isinstance(value, Gio.File):
            p = value.get_path()
            if p:
                paths.append(p)
        elif isinstance(value, str):
            for raw_line in value.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("file://"):
                    parsed = urllib.parse.urlparse(line)
                    p = urllib.parse.unquote(parsed.path)
                    if p:
                        paths.append(p)
                else:
                    paths.append(line)
        if not paths:
            return False
        text = " ".join(shlex.quote(p) for p in paths) + " "
        try:
            self.vte.feed_child(text.encode("utf-8"))
        except TypeError:
            self.vte.feed_child(text, len(text))
        self.vte.grab_focus()
        return True

    def _ensure_context_menu(self):
        if self._context_menu is not None:
            return
        popover = Gtk.Popover()
        popover.set_has_arrow(False)
        popover.set_autohide(True)
        popover.add_css_class("tuxixi-context-menu")
        popover.set_parent(self.vte)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)

        def _add_item(label, callback):
            btn = Gtk.Button(label=label)
            btn.add_css_class("tuxixi-menu-item")
            lbl = btn.get_child()
            if isinstance(lbl, Gtk.Label):
                lbl.set_xalign(0.0)

            def _clicked(_b):
                popover.popdown()
                callback()

            btn.connect("clicked", _clicked)
            vbox.append(btn)
            return btn

        def _add_sep():
            sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            sep.add_css_class("tuxixi-menu-sep")
            vbox.append(sep)
            return sep

        self._open_link_btn = _add_item("Open Link", self._open_context_url)
        self._copy_link_btn = _add_item("Copy Link", self._copy_context_url)
        self._link_menu_sep = _add_sep()
        self._copy_menu_btn = _add_item("Copy", self.vte.copy_clipboard)
        _add_item("Paste", self.vte.paste_clipboard)
        _add_sep()
        _add_item("New Tab", lambda: self.emit("request-new-tab"))
        _add_item("Split Right", lambda: self.emit("request-split", "horizontal"))
        _add_item("Split Down", lambda: self.emit("request-split", "vertical"))
        _add_sep()
        _add_item("Clear", self._clear_terminal)
        _add_item("Appearance", lambda: self.emit("request-theme-studio"))

        popover.set_child(vbox)
        self._context_menu = popover

    def _open_context_url(self):
        url = self._context_url
        if not url:
            return
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception:
            pass

    def _copy_context_url(self):
        url = self._context_url
        if not url:
            return
        try:
            clipboard = self.vte.get_clipboard()
            if clipboard is not None:
                clipboard.set(url)
        except Exception:
            pass

    def _clear_terminal(self):
        self.vte.reset(False, True)
        try:
            self.vte.feed_child(b"\x0c")
        except TypeError:
            self.vte.feed_child("\x0c", 1)

    def _on_right_click(self, gesture, _n_press, x, y):
        if self._closed:
            return
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._ensure_context_menu()
        self._context_url = self._get_url_at(x, y)
        has_url = bool(self._context_url)
        if self._open_link_btn is not None:
            self._open_link_btn.set_visible(has_url)
        if self._copy_link_btn is not None:
            self._copy_link_btn.set_visible(has_url)
        if self._link_menu_sep is not None:
            self._link_menu_sep.set_visible(has_url)
        if self._copy_menu_btn is not None:
            self._copy_menu_btn.set_sensitive(self.vte.get_has_selection())
        rect = Gdk.Rectangle()
        rect.x = int(x)
        rect.y = int(y)
        rect.width = 1
        rect.height = 1
        self._context_menu.set_pointing_to(rect)
        self._context_menu.popup()

    def cleanup(self):
        self._closed = True
        if self._context_menu is not None:
            try:
                self._context_menu.unparent()
            except Exception:
                pass
            self._context_menu = None
            self._copy_menu_btn = None
            self._open_link_btn = None
            self._copy_link_btn = None
            self._link_menu_sep = None
            self._context_url = None
        if self._child_pid is not None:
            try:
                pty = self.vte.get_pty()
                if pty is not None:
                    fd = pty.get_fd()
                    if fd >= 0:
                        fg_pgid = os.tcgetpgrp(fd)
                        if fg_pgid > 0 and fg_pgid != os.getpgrp():
                            os.killpg(fg_pgid, signal.SIGHUP)
            except OSError:
                pass
            try:
                os.kill(self._child_pid, signal.SIGHUP)
            except OSError:
                pass
            self._child_pid = None
        if self._cancellable is not None:
            self._cancellable.cancel()
        if self._banner_proc is not None:
            try:
                self._banner_proc.force_exit()
            except Exception:
                pass
            self._banner_proc = None
        if self._settings_handler_id is not None:
            if self.settings.handler_is_connected(self._settings_handler_id):
                self.settings.disconnect(self._settings_handler_id)
            self._settings_handler_id = None

    def _on_destroy(self, _widget):
        self.cleanup()

    def _on_focus_enter(self, _controller):
        if not self._closed:
            self.emit("pane-focused")

    def grab_terminal_focus(self):
        self.vte.grab_focus()

    def get_running_process_name(self):
        """Return the active foreground process name if a child command is running, else None."""
        if self._closed or self._child_pid is None:
            return None
        try:
            pty = self.vte.get_pty()
            if pty is None:
                return None
            fd = pty.get_fd()
            if fd < 0:
                return None
            fg_pgid = os.tcgetpgrp(fd)
            if fg_pgid <= 0:
                return None
            shell_pgid = os.getpgid(self._child_pid)
            if fg_pgid == shell_pgid:
                return None
            try:
                with open(f"/proc/{fg_pgid}/comm", "r", encoding="utf-8") as f:
                    name = f.read().strip()
                if name:
                    return name
            except OSError:
                pass
            return "command"
        except OSError:
            return None

    def has_running_process(self):
        return self.get_running_process_name() is not None

    def get_current_cwd(self):
        uri = self.vte.get_current_directory_uri()
        if uri:
            try:
                path, _ = GLib.filename_from_uri(uri)
                if path and os.path.isdir(path):
                    return path
            except GLib.Error:
                pass
        return self.initial_cwd

    def get_dynamic_title(self):
        home = os.path.expanduser("~")
        raw_title = (self.vte.get_window_title() or "").strip()

        if raw_title:
            if ":" in raw_title and "@" in raw_title.split(":", 1)[0]:
                raw_title = raw_title.split(":", 1)[1].strip()

            if raw_title.startswith(home):
                raw_title = "~" + raw_title[len(home):]

            if raw_title in ("~", "/"):
                return raw_title

            if "/" in raw_title and not raw_title.startswith("-"):
                base = os.path.basename(raw_title.rstrip("/"))
                if base:
                    return base
            return raw_title

        cwd = self.get_current_cwd()
        if cwd:
            if os.path.normpath(cwd) == os.path.normpath(home):
                return "~"
            base = os.path.basename(cwd.rstrip("/"))
            return base or "/"

        return "Terminal"

    def _on_vte_title_changed(self, _vte):
        self.emit("title-changed", self.get_dynamic_title())

    def _on_settings_changed(self, _settings, key, _value):
        if key in ("font", "font_size", "line_height"):
            self._apply_font()
        elif key in ("cursor_shape", "cursor_blink"):
            self._apply_cursor()
        elif key == "padding":
            self._apply_padding()
        elif key in (
            "theme",
            "transparent",
            "blur_mode",
            "text_color",
            "blur_text_color",
            "theme_opacity",
        ):
            self._apply_theme()

    def _apply_font(self):
        font = self.settings.get("font", "Monospace")
        size = self.settings.get("font_size", 11)
        line_height = float(self.settings.get("line_height", 1.0))
        description = Pango.FontDescription.new()
        description.set_family(font)
        description.set_size(size * Pango.SCALE)
        self.vte.set_font(description)
        if hasattr(self.vte, "set_cell_height_scale"):
            self.vte.set_cell_height_scale(line_height)

    def _apply_cursor(self):
        shape_key = self.settings.get("cursor_shape", "block")
        blink_on = bool(self.settings.get("cursor_blink", True))
        self.vte.set_cursor_shape(
            CURSOR_SHAPE_MAP.get(shape_key, Vte.CursorShape.BLOCK)
        )
        self.vte.set_cursor_blink_mode(
            Vte.CursorBlinkMode.SYSTEM if blink_on else Vte.CursorBlinkMode.OFF
        )

    def _apply_padding(self):
        pad = int(self.settings.get("padding", 6))
        self.vte.set_margin_start(pad)
        self.vte.set_margin_end(pad)
        self.vte.set_margin_top(pad)
        self.vte.set_margin_bottom(pad)

    def _apply_theme(self):
        theme_name = self.settings.get("theme", "Alacritty Dark")
        transparent = bool(self.settings.get("transparent", False))
        blur_mode = self.settings.get("blur_mode", "off")
        text_color = self.settings.get("text_color", "")
        blur_text_color = self.settings.get("blur_text_color", "")
        theme_opacity = float(self.settings.get("theme_opacity", 1.0))
        is_translucent = transparent or blur_mode in ("static", "smoky") or theme_opacity < 0.995

        bg, fg = get_colors(
            theme_name,
            transparent=transparent,
            blur_mode=blur_mode,
            text_color=text_color,
            blur_text_color=blur_text_color,
            theme_opacity=theme_opacity,
        )
        palette = get_palette(
            theme_name,
            transparent=transparent,
            blur_mode=blur_mode,
        )

        if hasattr(self.vte, "set_clear_background"):
            self.vte.set_clear_background(not is_translucent)

        if hasattr(self.vte, "set_colors"):
            self.vte.set_colors(fg, bg, palette)
        else:
            self.vte.set_color_background(bg)
            self.vte.set_color_foreground(fg)

    def _get_default_shell(self):
        try:
            shell = pwd.getpwuid(os.getuid()).pw_shell
            if shell and os.path.isfile(shell) and os.access(shell, os.X_OK):
                return shell
        except (KeyError, OSError):
            pass

        shell = os.environ.get("SHELL", "/bin/sh")
        if os.path.isfile(shell) and os.access(shell, os.X_OK):
            return shell
        return "/bin/sh"

    def _get_shell_argv(self, shell):
        # Launch a standard interactive (non-login) shell so distro login
        # profiles (e.g. Debian /etc/profile) do not overwrite PATH and strip
        # TUXIXI's private bin directory.
        return [shell, "-i"]

    def _ensure_user_exec_if_needed(self, path):
        if os.access(path, os.X_OK):
            return
        try:
            st = os.stat(path)
            if st.st_uid == os.getuid():
                os.chmod(path, st.st_mode | stat.S_IXUSR)
        except OSError:
            pass

    def _check_managed_binaries(self, bin_dir):
        if not os.path.isdir(bin_dir):
            return
        self._ensure_user_exec_if_needed(bin_dir)
        for name in MANAGED_BINARIES:
            path = os.path.join(bin_dir, name)
            if os.path.isfile(path):
                self._ensure_user_exec_if_needed(path)

    def _start_session(self):
        project_dir = os.path.dirname(os.path.abspath(__file__))
        bin_dir = os.path.join(project_dir, "bin")
        self._check_managed_binaries(bin_dir)

        if not self.command_argv:
            banner = (
                f"\033[1m\033[38;2;192;132;252m◆ TUXIXI Terminal\033[0m "
                f"\033[38;2;148;163;184mv{APP_VERSION}\033[0m "
                f"\033[38;2;148;163;184m— Type\033[0m "
                f"\033[38;2;163;230;53mtuxixi --help\033[0m "
                f"\033[38;2;148;163;184mto view available commands and shortcuts.\033[0m\r\n\r\n"
            )
            self.vte.feed(banner.encode("utf-8"))
        self._spawn_shell_pty(bin_dir)

    def _spawn_shell_pty(self, bin_dir):
        if self._closed:
            return
        if self.command_argv:
            argv = list(self.command_argv)
        else:
            shell = self._get_default_shell()
            argv = self._get_shell_argv(shell)

        env = os.environ.copy()

        for foreign_var in (
            "KITTY_WINDOW_ID", "KITTY_PID",
            "KONSOLE_VERSION", "KONSOLE_DBUS_SESSION", "KONSOLE_DBUS_WINDOW",
            "ALACRITTY_WINDOW_ID", "ALACRITTY_SOCKET", "ALACRITTY_LOG",
            "GNOME_TERMINAL_SCREEN", "GNOME_TERMINAL_SERVICE",
            "WEZTERM_EXECUTABLE", "WEZTERM_PANE",
            "VSCODE_INJECTION", "VSCODE_GIT_IPC_HANDLE",
            "TILIX_ID", "TERMINATOR_UUID", "FOOT_PID",
        ):
            env.pop(foreign_var, None)
        env["TUXIXI_SESSION"] = "1"
        env["TUXIXI_BIN_DIR"] = bin_dir
        env["TERM"] = "xterm-256color"
        env["TERM_PROGRAM"] = "tuxixi"
        env["TERM_PROGRAM_VERSION"] = APP_VERSION
        env["COLORTERM"] = "truecolor"

        raw_paths = env.get("PATH", "").split(os.pathsep)
        paths = []
        for p in raw_paths:
            if p and p not in paths:
                paths.append(p)
        if os.path.isdir(bin_dir) and bin_dir not in paths:
            paths.append(bin_dir)
        env["PATH"] = os.pathsep.join(paths)

        cwd = (
            self.initial_cwd
            if os.path.isdir(self.initial_cwd)
            else os.path.expanduser("~")
        )

        def on_spawn_complete(_terminal, pid, error, _user_data=None):
            if error:
                if not self._closed:
                    print(
                        f"Error: Shell did not work. - {error.message}",
                        file=sys.stderr,
                    )
            else:
                self._child_pid = pid

        self.vte.spawn_async(
            Vte.PtyFlags.DEFAULT,
            cwd,
            argv,
            [f"{key}={value}" for key, value in env.items()],
            GLib.SpawnFlags.DEFAULT,
            None,
            None,
            -1,
            self._cancellable,
            on_spawn_complete,
            None,
        )

    def _on_child_exited(self, _terminal, status):
        self._child_pid = None
        if not self._closed:
            self.emit("session-closed", status)

    def _on_key_pressed(self, _controller, keyval, _keycode, state):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)

        if alt and not ctrl and not shift and keyval in ALT_NUMBER_KEYS:
            self.emit("request-select-tab-index", ALT_NUMBER_KEYS[keyval])
            return True

        if not ctrl:
            return False

        if alt and not shift:
            if keyval == Gdk.KEY_Left:
                self.emit("request-resize-pane", "left")
                return True
            if keyval == Gdk.KEY_Right:
                self.emit("request-resize-pane", "right")
                return True
            if keyval == Gdk.KEY_Up:
                self.emit("request-resize-pane", "up")
                return True
            if keyval == Gdk.KEY_Down:
                self.emit("request-resize-pane", "down")
                return True

        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_KP_Tab):
            self.emit("request-switch-tab", -1 if shift else 1)
            return True
        if not shift and keyval == Gdk.KEY_Page_Down:
            self.emit("request-switch-tab", 1)
            return True
        if not shift and keyval == Gdk.KEY_Page_Up:
            self.emit("request-switch-tab", -1)
            return True

        if not shift and keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.settings.change_font_size(1)
            return True
        if not shift and keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.settings.change_font_size(-1)
            return True
        if not shift and keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.settings.reset_font_size()
            return True

        if not shift:
            return False

        if keyval in (Gdk.KEY_C, Gdk.KEY_c):
            self.vte.copy_clipboard()
            return True
        if keyval in (Gdk.KEY_V, Gdk.KEY_v):
            self.vte.paste_clipboard()
            return True
        # Hardware keycode 19 is the '0' key (Shift+0 yields '=' on TR/AZ layouts)
        if keyval in (Gdk.KEY_0, Gdk.KEY_parenright, Gdk.KEY_KP_0) or (
            keyval == Gdk.KEY_equal and _keycode == 19
        ):
            self.settings.reset_font_size()
            return True
        if keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.settings.change_font_size(1)
            return True
        if keyval in (Gdk.KEY_minus, Gdk.KEY_underscore, Gdk.KEY_KP_Subtract):
            self.settings.change_font_size(-1)
            return True
        if keyval in (Gdk.KEY_T, Gdk.KEY_t):
            self.settings.cycle_theme()
            return True
        if keyval in (Gdk.KEY_F, Gdk.KEY_f):
            self.settings.cycle_font()
            return True
        if keyval in (Gdk.KEY_P, Gdk.KEY_p):
            self.emit("request-theme-studio")
            return True
        if keyval in (Gdk.KEY_O, Gdk.KEY_o):
            self.settings.toggle_transparency()
            return True
        if keyval in (Gdk.KEY_B, Gdk.KEY_b):
            self.settings.cycle_blur_mode()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.emit("request-new-tab")
            return True
        if keyval in (Gdk.KEY_D, Gdk.KEY_d):
            self.emit("request-split", "horizontal")
            return True
        if keyval in (Gdk.KEY_E, Gdk.KEY_e):
            self.emit("request-split", "vertical")
            return True
        if keyval == Gdk.KEY_Left:
            self.emit("request-focus-pane", "left")
            return True
        if keyval == Gdk.KEY_Right:
            self.emit("request-focus-pane", "right")
            return True
        if keyval == Gdk.KEY_Up:
            self.emit("request-focus-pane", "up")
            return True
        if keyval == Gdk.KEY_Down:
            self.emit("request-focus-pane", "down")
            return True
        if keyval in (Gdk.KEY_W, Gdk.KEY_w):
            self.emit("request-close-tab")
            return True
        if keyval in (Gdk.KEY_N, Gdk.KEY_n):
            self.emit("request-new-window", self.get_current_cwd())
            return True
        return False
