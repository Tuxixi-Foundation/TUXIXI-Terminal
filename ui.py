import math
import os
import time
import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gtk, Gdk, GLib, Pango
from settings import (
    APP_VERSION,
    DEFAULT_SETTINGS,
    get_available_fonts,
    is_snow_active,
    trim_memory,
)
from terminal import TuxixiTerminal
from themes import (
    THEMES,
    THEME_NAMES,
    detect_wallpaper_path,
    get_effective_fg_hex,
    save_custom_theme,
    delete_custom_theme,
    is_custom_theme,
)


def _rgba_to_hex(rgba):
    r = max(0, min(255, int(round(rgba.red * 255))))
    g = max(0, min(255, int(round(rgba.green * 255))))
    b = max(0, min(255, int(round(rgba.blue * 255))))
    return f"#{r:02X}{g:02X}{b:02X}"


class ThemeStudioDialog(Gtk.Window):
    """Minimal GTK 4 Theme & Font Studio (Ctrl+Shift+P or '◈' button)."""

    def __init__(self, parent_window, settings_manager):
        super().__init__(
            title="Appearance",
            transient_for=parent_window,
            modal=False,
            resizable=True,
            default_width=420,
            default_height=480,
        )
        self.set_size_request(380, 440)
        self.add_css_class("tuxixi-studio")
        self.settings = settings_manager
        self._preview_css = Gtk.CssProvider()
        self._syncing = False
        self._show_all_fonts = False
        self._fonts_loaded = False
        self._font_names = []
        self._theme_rows = {}
        self._font_rows = {}
        self._settings_handler_id = None

        header = Gtk.HeaderBar()
        header.set_show_title_buttons(True)
        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.set_margin_start(14)
        root.set_margin_end(14)
        root.set_margin_top(10)
        root.set_margin_bottom(12)
        self.set_child(root)

        # 1. Navigation (Themes | Fonts | Terminal | Custom)
        seg_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        seg_bar.set_homogeneous(True)
        seg_bar.add_css_class("tuxixi-seg-bar")

        self._seg_buttons = {}
        for page_id, label in (
            ("themes", "Themes"),
            ("fonts", "Fonts"),
            ("terminal", "Terminal"),
            ("custom", "Custom"),
        ):
            btn = Gtk.Button(label=label)
            btn.add_css_class("tuxixi-seg-btn")
            btn.connect("clicked", lambda _b, pid=page_id: self._switch_page(pid))
            seg_bar.append(btn)
            self._seg_buttons[page_id] = btn
        root.append(seg_bar)

        # 2. Pages Stack
        self.studio_stack = Gtk.Stack()
        self.studio_stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.studio_stack.set_vexpand(True)
        root.append(self.studio_stack)

        self.studio_stack.add_named(self._build_themes_page(), "themes")
        self.studio_stack.add_named(self._build_fonts_page(), "fonts")
        self.studio_stack.add_named(self._build_terminal_page(), "terminal")
        self.studio_stack.add_named(self._build_custom_page(), "custom")

        # 3. Live Preview Box
        self.preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.preview_box.add_css_class("tuxixi-studio-preview")
        self.preview_box.get_style_context().add_provider(
            self._preview_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1
        )
        preview_line = Gtk.Label(label="~ $ echo 'Hello, TUXIXI!' 0123456789", xalign=0)
        preview_line.set_ellipsize(Pango.EllipsizeMode.END)
        self.preview_box.append(preview_line)
        root.append(self.preview_box)

        self.status_lbl = Gtk.Label(label="", xalign=0)
        self.status_lbl.add_css_class("tuxixi-studio-status")
        root.append(self.status_lbl)

        # Initial load (fonts are loaded lazily when opening the Fonts tab)
        self._switch_page("themes")
        self._load_current_theme()

        self._settings_handler_id = self.settings.connect(
            "settings-changed", self._on_external_settings_changed
        )
        self.connect("close-request", self._on_studio_close_request)
        self.connect("destroy", self._on_studio_destroy)

    # ------------------------------------------------------------------
    # Page builders (Themes / Fonts / Custom)
    # ------------------------------------------------------------------
    def _build_themes_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        self.theme_search = Gtk.SearchEntry()
        self.theme_search.props.placeholder_text = "Search themes..."
        self.theme_search.add_css_class("tuxixi-studio-search")
        self.theme_search.connect("search-changed", self._on_theme_search_changed)
        page.append(self.theme_search)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.add_css_class("tuxixi-studio-list-frame")

        self.theme_listbox = Gtk.ListBox()
        self.theme_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.theme_listbox.set_activate_on_single_click(True)
        self.theme_listbox.add_css_class("tuxixi-studio-list")
        self.theme_listbox.set_filter_func(self._filter_theme_row)
        self.theme_listbox.connect("row-activated", self._on_theme_row_activated)
        scroller.set_child(self.theme_listbox)
        page.append(scroller)

        # Text color settings
        opts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        opts_box.set_margin_top(2)

        # Active mode text color (Normal mode -> theme override; Blur/Glass -> blur text)
        fg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.active_fg_lbl = Gtk.Label(label="Text Color", xalign=0)
        self.active_fg_lbl.add_css_class("tuxixi-studio-heading")
        self.active_fg_lbl.set_hexpand(True)
        self.active_fg_btn = self._make_color_button("#F8FAFC", self._on_active_fg_picked)
        self.lock_fg_check = Gtk.CheckButton(label="Keep")
        self.lock_fg_check.set_tooltip_text("Keep this text color for all themes")
        self.lock_fg_check.connect("toggled", self._on_lock_fg_toggled)
        fg_reset = Gtk.Button(label="Reset")
        fg_reset.add_css_class("tuxixi-pill-btn")
        fg_reset.set_tooltip_text("Reset text color to default")
        fg_reset.connect("clicked", self._on_active_fg_reset)
        fg_row.append(self.active_fg_lbl)
        fg_row.append(self.active_fg_btn)
        fg_row.append(self.lock_fg_check)
        fg_row.append(fg_reset)
        opts_box.append(fg_row)

        # Opacity slider (hidden in Static Blur where wallpaper covers background)
        self.opacity_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        op_lbl = Gtk.Label(label="Opacity", xalign=0)
        op_lbl.add_css_class("tuxixi-studio-heading")
        self.opacity_row.append(op_lbl)

        self.opacity_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 35, 100, 1
        )
        self.opacity_scale.set_draw_value(False)
        self.opacity_scale.set_hexpand(True)
        self.opacity_scale.connect("value-changed", self._on_opacity_changed)
        self.opacity_row.append(self.opacity_scale)

        self.opacity_val_lbl = Gtk.Label(label="100%", xalign=1)
        self.opacity_val_lbl.add_css_class("tuxixi-size-badge")
        self.opacity_row.append(self.opacity_val_lbl)
        opts_box.append(self.opacity_row)

        # Smoky darkness slider (visible only in Smoky blur mode)
        self.smoky_dark_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sd_lbl = Gtk.Label(label="Smoky Dark", xalign=0)
        sd_lbl.add_css_class("tuxixi-studio-heading")
        self.smoky_dark_row.append(sd_lbl)

        self.smoky_dark_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 0, 100, 1
        )
        self.smoky_dark_scale.set_draw_value(False)
        self.smoky_dark_scale.set_hexpand(True)
        self.smoky_dark_scale.connect("value-changed", self._on_smoky_darkness_changed)
        self.smoky_dark_row.append(self.smoky_dark_scale)

        self.smoky_dark_lbl = Gtk.Label(label="50%", xalign=1)
        self.smoky_dark_lbl.add_css_class("tuxixi-size-badge")
        self.smoky_dark_row.append(self.smoky_dark_lbl)
        opts_box.append(self.smoky_dark_row)

        page.append(opts_box)

        self._rebuild_theme_list()
        return page

    def _build_fonts_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.font_search = Gtk.SearchEntry()
        self.font_search.props.placeholder_text = "Search fonts..."
        self.font_search.set_hexpand(True)
        self.font_search.add_css_class("tuxixi-studio-search")
        self.font_search.connect("search-changed", self._on_font_search_changed)
        top_row.append(self.font_search)

        self.mono_filter_btn = Gtk.Button(label="Mono")
        self.mono_filter_btn.add_css_class("tuxixi-pill-btn")
        self.mono_filter_btn.connect("clicked", lambda _b: self._set_font_scope(False))
        top_row.append(self.mono_filter_btn)

        self.all_filter_btn = Gtk.Button(label="All")
        self.all_filter_btn.add_css_class("tuxixi-pill-btn")
        self.all_filter_btn.connect("clicked", lambda _b: self._set_font_scope(True))
        top_row.append(self.all_filter_btn)
        page.append(top_row)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.add_css_class("tuxixi-studio-list-frame")

        self.font_listbox = Gtk.ListBox()
        self.font_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.font_listbox.set_activate_on_single_click(True)
        self.font_listbox.add_css_class("tuxixi-studio-list")
        self.font_listbox.set_filter_func(self._filter_font_row)
        self.font_listbox.connect("row-activated", self._on_font_row_activated)
        scroller.set_child(self.font_listbox)
        page.append(scroller)

        # Font size and reset controls
        ctrl_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ctrl_card.set_margin_top(2)

        size_lbl = Gtk.Label(label="Size", xalign=0)
        size_lbl.add_css_class("tuxixi-studio-heading")
        size_lbl.set_hexpand(True)
        ctrl_card.append(size_lbl)

        dec_btn = Gtk.Button(label="−")
        dec_btn.add_css_class("tuxixi-pill-btn")
        dec_btn.connect("clicked", lambda _b: self._step_font_size(-1))
        ctrl_card.append(dec_btn)

        self.font_size_badge = Gtk.Label(
            label=f"{self.settings.get('font_size', DEFAULT_SETTINGS['font_size'])} pt"
        )
        self.font_size_badge.add_css_class("tuxixi-size-badge")
        ctrl_card.append(self.font_size_badge)

        inc_btn = Gtk.Button(label="+")
        inc_btn.add_css_class("tuxixi-pill-btn")
        inc_btn.connect("clicked", lambda _b: self._step_font_size(1))
        ctrl_card.append(inc_btn)

        self.font_reset_btn = Gtk.Button(label="Reset")
        self.font_reset_btn.add_css_class("tuxixi-pill-btn")
        self.font_reset_btn.set_tooltip_text("Reset font, size, and line height to defaults")
        self.font_reset_btn.connect("clicked", self._on_font_reset_clicked)
        ctrl_card.append(self.font_reset_btn)

        page.append(ctrl_card)

        # Line height control
        lh_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        lh_lbl = Gtk.Label(label="Line Height", xalign=0)
        lh_lbl.add_css_class("tuxixi-studio-heading")
        lh_lbl.set_hexpand(True)
        lh_card.append(lh_lbl)

        lh_dec = Gtk.Button(label="−")
        lh_dec.add_css_class("tuxixi-pill-btn")
        lh_dec.connect("clicked", lambda _b: self._step_line_height(-0.05))
        lh_card.append(lh_dec)

        self.line_height_badge = Gtk.Label(
            label=f"{float(self.settings.get('line_height', DEFAULT_SETTINGS['line_height'])):.2f}"
        )
        self.line_height_badge.add_css_class("tuxixi-size-badge")
        lh_card.append(self.line_height_badge)

        lh_inc = Gtk.Button(label="+")
        lh_inc.add_css_class("tuxixi-pill-btn")
        lh_inc.connect("clicked", lambda _b: self._step_line_height(0.05))
        lh_card.append(lh_inc)

        page.append(lh_card)
        return page

    def _make_setting_row(self, title, subtitle=None):
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.add_css_class("tuxixi-setting-row")
        row.set_valign(Gtk.Align.CENTER)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_box.set_hexpand(True)
        text_box.set_valign(Gtk.Align.CENTER)

        title_lbl = Gtk.Label(label=title, xalign=0)
        title_lbl.add_css_class("tuxixi-row-title")
        text_box.append(title_lbl)

        if subtitle:
            sub_lbl = Gtk.Label(label=subtitle, xalign=0)
            sub_lbl.add_css_class("tuxixi-setting-sub")
            text_box.append(sub_lbl)

        row.append(text_box)
        return row

    def _build_terminal_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_margin_top(2)

        # 1. Cursor style
        cursor_row = self._make_setting_row("Cursor Style", "Shape inside terminal")
        cursor_btns_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        cursor_btns_box.set_valign(Gtk.Align.CENTER)
        self._cursor_btns = {}
        for shape_id, shape_lbl in (
            ("block", "Block"),
            ("ibeam", "Beam"),
            ("underline", "Line"),
        ):
            btn = Gtk.Button(label=shape_lbl)
            btn.add_css_class("tuxixi-pill-btn")
            btn.connect("clicked", lambda _b, sid=shape_id: self._on_cursor_shape_clicked(sid))
            cursor_btns_box.append(btn)
            self._cursor_btns[shape_id] = btn
        cursor_row.append(cursor_btns_box)
        page.append(cursor_row)

        # 2. Cursor blink
        blink_row = self._make_setting_row("Cursor Blink", "Off reduces idle CPU usage")
        self.cursor_blink_switch = Gtk.Switch()
        self.cursor_blink_switch.set_valign(Gtk.Align.CENTER)
        self.cursor_blink_switch.connect("notify::active", self._on_cursor_blink_toggled)
        blink_row.append(self.cursor_blink_switch)
        page.append(blink_row)

        # 3. Inner padding
        pad_row = self._make_setting_row("Inner Padding", "Space around terminal content")
        pad_ctrl = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        pad_ctrl.set_valign(Gtk.Align.CENTER)

        pad_dec = Gtk.Button(label="−")
        pad_dec.add_css_class("tuxixi-pill-btn")
        pad_dec.connect("clicked", lambda _b: self._step_padding(-2))
        pad_ctrl.append(pad_dec)

        self.padding_badge = Gtk.Label(
            label=f"{self.settings.get('padding', DEFAULT_SETTINGS['padding'])} px"
        )
        self.padding_badge.add_css_class("tuxixi-size-badge")
        pad_ctrl.append(self.padding_badge)

        pad_inc = Gtk.Button(label="+")
        pad_inc.add_css_class("tuxixi-pill-btn")
        pad_inc.connect("clicked", lambda _b: self._step_padding(2))
        pad_ctrl.append(pad_inc)

        pad_row.append(pad_ctrl)
        page.append(pad_row)

        # 4. Tab bar style
        tab_row = self._make_setting_row(
            "Tab Bar", "Minimal hides tabs when only one is open"
        )
        tab_btns_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        tab_btns_box.set_valign(Gtk.Align.CENTER)
        self._tab_style_btns = {}
        for style_id, style_lbl in (
            ("minimal", "Minimal"),
            ("classic", "Classic"),
        ):
            btn = Gtk.Button(label=style_lbl)
            btn.add_css_class("tuxixi-pill-btn")
            btn.connect("clicked", lambda _b, sid=style_id: self._on_tab_style_clicked(sid))
            tab_btns_box.append(btn)
            self._tab_style_btns[style_id] = btn
        tab_row.append(tab_btns_box)
        page.append(tab_row)

        # 5. GPU acceleration
        gpu_row = self._make_setting_row(
            "GPU Acceleration", "GTK4 hardware rendering (restart required)"
        )
        self.gpu_switch = Gtk.Switch()
        self.gpu_switch.set_valign(Gtk.Align.CENTER)
        self.gpu_switch.connect("notify::active", self._on_gpu_toggled)
        gpu_row.append(self.gpu_switch)
        page.append(gpu_row)

        # 6. Winter snow drift overlay
        snow_row = self._make_setting_row(
            "Winter Snow", "Auto enables during your local winter"
        )
        snow_btns_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        snow_btns_box.set_valign(Gtk.Align.CENTER)
        self._snow_btns = {}
        for mode_id, mode_lbl in (
            ("auto", "Auto"),
            ("on", "On"),
            ("off", "Off"),
        ):
            btn = Gtk.Button(label=mode_lbl)
            btn.add_css_class("tuxixi-pill-btn")
            btn.connect("clicked", lambda _b, mid=mode_id: self._on_snow_mode_clicked(mid))
            snow_btns_box.append(btn)
            self._snow_btns[mode_id] = btn
        snow_row.append(snow_btns_box)
        page.append(snow_row)

        # 7. Falling snow animation toggle
        fall_row = self._make_setting_row(
            "Falling Snow", "Gentle snowfall above drift (Off = 0% CPU)"
        )
        self.snow_fall_switch = Gtk.Switch()
        self.snow_fall_switch.set_valign(Gtk.Align.CENTER)
        self.snow_fall_switch.connect("notify::active", self._on_snow_fall_toggled)
        fall_row.append(self.snow_fall_switch)
        page.append(fall_row)

        # 8. Background update check toggle
        upd_row = self._make_setting_row(
            "Update Check", "Notify when a new version is available (once per 24h)"
        )
        self.update_check_switch = Gtk.Switch()
        self.update_check_switch.set_valign(Gtk.Align.CENTER)
        self.update_check_switch.connect("notify::active", self._on_update_check_toggled)
        upd_row.append(self.update_check_switch)
        page.append(upd_row)

        self._sync_cursor_controls()
        self._sync_extra_controls()

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        scroller.set_child(page)
        return scroller

    def _build_custom_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)

        self.name_entry = Gtk.Entry()
        self.name_entry.set_placeholder_text("Theme name")
        self.name_entry.add_css_class("tuxixi-studio-input")
        page.append(self.name_entry)

        colors_grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        colors_grid.set_hexpand(True)

        bg_lbl = Gtk.Label(label="Background", xalign=0)
        bg_lbl.add_css_class("tuxixi-row-title")
        self.bg_hex_lbl = Gtk.Label(label="#1D1F21", xalign=1)
        self.bg_hex_lbl.add_css_class("tuxixi-studio-hex")
        self.bg_hex_lbl.set_hexpand(True)
        self.bg_btn = self._make_color_button("#1D1F21", self._on_color_picked)

        fg_lbl = Gtk.Label(label="Text", xalign=0)
        fg_lbl.add_css_class("tuxixi-row-title")
        self.fg_hex_lbl = Gtk.Label(label="#C5C8C6", xalign=1)
        self.fg_hex_lbl.add_css_class("tuxixi-studio-hex")
        self.fg_hex_lbl.set_hexpand(True)
        self.fg_btn = self._make_color_button("#C5C8C6", self._on_color_picked)

        colors_grid.attach(bg_lbl, 0, 0, 1, 1)
        colors_grid.attach(self.bg_hex_lbl, 1, 0, 1, 1)
        colors_grid.attach(self.bg_btn, 2, 0, 1, 1)

        colors_grid.attach(fg_lbl, 0, 1, 1, 1)
        colors_grid.attach(self.fg_hex_lbl, 1, 1, 1, 1)
        colors_grid.attach(self.fg_btn, 2, 1, 1, 1)
        page.append(colors_grid)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.END)
        btn_row.set_margin_top(6)

        self.delete_btn = Gtk.Button(label="Delete")
        self.delete_btn.add_css_class("tuxixi-studio-delete")
        self.delete_btn.connect("clicked", self._on_delete_clicked)
        btn_row.append(self.delete_btn)

        self.save_btn = Gtk.Button(label="Save")
        self.save_btn.add_css_class("tuxixi-studio-save")
        self.save_btn.connect("clicked", self._on_save_clicked)
        btn_row.append(self.save_btn)

        page.append(btn_row)
        return page

    # ------------------------------------------------------------------
    # Navigation and lifecycle
    # ------------------------------------------------------------------
    def _switch_page(self, page_id):
        if page_id == "fonts" and not self._fonts_loaded:
            self._fonts_loaded = True
            self._load_font_controls()
        self.studio_stack.set_visible_child_name(page_id)
        for pid, btn in self._seg_buttons.items():
            if pid == page_id:
                btn.add_css_class("active")
            else:
                btn.remove_css_class("active")

    def _disconnect_settings(self):
        if self._settings_handler_id is not None:
            if self.settings.handler_is_connected(self._settings_handler_id):
                self.settings.disconnect(self._settings_handler_id)
            self._settings_handler_id = None

    def _release_lists(self):
        self._clear_listbox(self.font_listbox)
        self._clear_listbox(self.theme_listbox)
        self._font_rows.clear()
        self._theme_rows.clear()
        self._font_names = []

    def _on_studio_close_request(self, _window):
        self._disconnect_settings()
        self._release_lists()
        return False

    def _on_studio_destroy(self, _widget):
        self._disconnect_settings()
        self._release_lists()

    # ------------------------------------------------------------------
    # Theme list logic
    # ------------------------------------------------------------------
    def _clear_listbox(self, listbox):
        child = listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            listbox.remove(child)
            child = nxt

    def _rebuild_theme_list(self):
        self._clear_listbox(self.theme_listbox)
        self._theme_rows.clear()
        current = self.settings.get("theme", "Alacritty Dark")

        for name in THEME_NAMES:
            bg_hex, fg_hex = THEMES.get(name, ("#1D1F21", "#C5C8C6"))
            row = Gtk.ListBoxRow()
            row._theme_name = name

            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hbox.set_valign(Gtk.Align.CENTER)

            swatch = Gtk.Label()
            swatch.add_css_class("tuxixi-swatch-pill")
            swatch.set_markup(
                f'<span background="{bg_hex}" foreground="{fg_hex}">  Aa  </span>'
            )
            hbox.append(swatch)

            name_lbl = Gtk.Label(label=name, xalign=0)
            name_lbl.add_css_class("tuxixi-row-title")
            name_lbl.set_hexpand(True)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            hbox.append(name_lbl)

            if is_custom_theme(name):
                badge = Gtk.Label(label="Custom")
                badge.add_css_class("tuxixi-custom-badge")
                hbox.append(badge)

            check_lbl = Gtk.Label(label="✓" if name == current else "")
            check_lbl.add_css_class("tuxixi-row-check")
            hbox.append(check_lbl)

            row._check_lbl = check_lbl
            row.set_child(hbox)
            if name == current:
                row.add_css_class("active-item")
            self.theme_listbox.append(row)
            self._theme_rows[name] = row

    def _filter_theme_row(self, row):
        query = self.theme_search.get_text().strip().casefold()
        if not query:
            return True
        return query in getattr(row, "_theme_name", "").casefold()

    def _on_theme_search_changed(self, _entry):
        self.theme_listbox.invalidate_filter()

    def _highlight_active_theme(self, theme_name):
        for name, row in self._theme_rows.items():
            is_cur = name == theme_name
            row._check_lbl.set_text("✓" if is_cur else "")
            if is_cur:
                row.add_css_class("active-item")
            else:
                row.remove_css_class("active-item")

    def _on_theme_row_activated(self, _listbox, row):
        if self._syncing or row is None:
            return
        theme_name = getattr(row, "_theme_name", None)
        if not theme_name:
            return
        self._syncing = True
        try:
            self._highlight_active_theme(theme_name)
            self._sync_inputs_from_theme(theme_name)
            self.settings.set("theme", theme_name)
            self.status_lbl.set_text(f"Theme applied: {theme_name}")
        finally:
            self._syncing = False
        self._sync_text_color_controls()
    # ------------------------------------------------------------------
    def _set_font_scope(self, show_all):
        self._show_all_fonts = bool(show_all)
        if self._show_all_fonts:
            self.all_filter_btn.add_css_class("active")
            self.mono_filter_btn.remove_css_class("active")
        else:
            self.mono_filter_btn.add_css_class("active")
            self.all_filter_btn.remove_css_class("active")
        self._rebuild_font_list()

    def _rebuild_font_list(self, select_font=None):
        current = select_font or self.settings.get("font", DEFAULT_SETTINGS["font"])
        mono_count = len(get_available_fonts(monospace_only=True))
        all_count = len(get_available_fonts(monospace_only=False))
        self.mono_filter_btn.set_label(f"Mono ({mono_count})")
        self.all_filter_btn.set_label(f"All ({all_count})")

        self._font_names = get_available_fonts(
            monospace_only=not self._show_all_fonts,
            current_font=current,
        )
        self._clear_listbox(self.font_listbox)
        self._font_rows.clear()

        for font_name in self._font_names:
            row = Gtk.ListBoxRow()
            row._font_name = font_name
            is_cur = font_name.casefold() == current.casefold()

            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            hbox.set_valign(Gtk.Align.CENTER)

            name_lbl = Gtk.Label(label=font_name, xalign=0)
            name_lbl.add_css_class("tuxixi-row-title")
            name_lbl.set_hexpand(True)
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            hbox.append(name_lbl)

            if not self._show_all_fonts:
                sample_lbl = Gtk.Label(label="Aa Bb 0123", xalign=1)
                sample_lbl.add_css_class("tuxixi-row-sample")
                attrs = Pango.AttrList()
                attrs.insert(Pango.attr_family_new(font_name))
                sample_lbl.set_attributes(attrs)
                hbox.append(sample_lbl)

            check_lbl = Gtk.Label(label="✓" if is_cur else "")
            check_lbl.add_css_class("tuxixi-row-check")
            hbox.append(check_lbl)

            row._check_lbl = check_lbl
            row.set_child(hbox)
            if is_cur:
                row.add_css_class("active-item")
            self.font_listbox.append(row)
            self._font_rows[font_name.casefold()] = row

        self.font_listbox.invalidate_filter()

    def _filter_font_row(self, row):
        query = self.font_search.get_text().strip().casefold()
        if not query:
            return True
        return query in getattr(row, "_font_name", "").casefold()

    def _on_font_search_changed(self, _entry):
        self.font_listbox.invalidate_filter()

    def _highlight_active_font(self, font_name):
        target = str(font_name).casefold()
        for key, row in self._font_rows.items():
            is_cur = key == target
            row._check_lbl.set_text("✓" if is_cur else "")
            if is_cur:
                row.add_css_class("active-item")
            else:
                row.remove_css_class("active-item")

    def _on_font_row_activated(self, _listbox, row):
        if self._syncing or row is None:
            return
        font_name = getattr(row, "_font_name", None)
        if not font_name:
            return
        self._syncing = True
        try:
            self._highlight_active_font(font_name)
            self.settings.set("font", font_name)
            self._update_preview(
                self._get_button_hex(self.bg_btn),
                self._get_button_hex(self.fg_btn),
            )
            self.status_lbl.set_text(f"Font applied: {font_name}")
        finally:
            self._syncing = False

    def _load_font_controls(self):
        current_font = self.settings.get("font", DEFAULT_SETTINGS["font"])
        current_size = self.settings.get("font_size", DEFAULT_SETTINGS["font_size"])
        self.font_size_badge.set_text(f"{current_size} pt")
        mono_fonts = get_available_fonts(monospace_only=True)
        in_mono = any(f.casefold() == current_font.casefold() for f in mono_fonts)
        self._set_font_scope(not in_mono)

    def _step_font_size(self, delta):
        current = self.settings.get("font_size", DEFAULT_SETTINGS["font_size"])
        new_size = max(6, min(48, int(current) + delta))
        self._syncing = True
        try:
            self.settings.set("font_size", new_size)
            self.font_size_badge.set_text(f"{new_size} pt")
            self._update_preview(
                self._get_button_hex(self.bg_btn),
                self._get_button_hex(self.fg_btn),
            )
            self.status_lbl.set_text(f"Font size: {new_size} pt")
        finally:
            self._syncing = False

    def _step_line_height(self, delta):
        current = float(self.settings.get("line_height", DEFAULT_SETTINGS["line_height"]))
        new_lh = round(max(1.0, min(1.3, current + delta)), 2)
        self._syncing = True
        try:
            self.settings.set("line_height", new_lh)
            self.line_height_badge.set_text(f"{new_lh:.2f}")
            self.status_lbl.set_text(f"Line height: {new_lh:.2f}")
        finally:
            self._syncing = False

    def _on_font_reset_clicked(self, _btn):
        default_font = DEFAULT_SETTINGS["font"]
        default_size = DEFAULT_SETTINGS["font_size"]
        default_lh = DEFAULT_SETTINGS["line_height"]
        self._syncing = True
        try:
            self.settings.set("font", default_font)
            self.settings.set("font_size", default_size)
            self.settings.set("line_height", default_lh)
            self.font_size_badge.set_text(f"{default_size} pt")
            self.line_height_badge.set_text(f"{default_lh:.2f}")
            self._highlight_active_font(default_font)
            self._update_preview(
                self._get_button_hex(self.bg_btn),
                self._get_button_hex(self.fg_btn),
            )
            self.status_lbl.set_text(f"Font reset: {default_font} {default_size} pt")
        finally:
            self._syncing = False

    def _on_external_settings_changed(self, _settings, key, value):
        if self._syncing:
            return
        if key == "font":
            if self._fonts_loaded:
                if str(value).casefold() in self._font_rows:
                    self._highlight_active_font(value)
                else:
                    self._rebuild_font_list(select_font=value)
            self._update_preview(
                self._get_button_hex(self.bg_btn),
                self._get_button_hex(self.fg_btn),
            )
            self.status_lbl.set_text(f"Font applied: {value}")
        elif key == "font_size":
            self.font_size_badge.set_text(f"{value} pt")
            self._update_preview(
                self._get_button_hex(self.bg_btn),
                self._get_button_hex(self.fg_btn),
            )
            self.status_lbl.set_text(f"Font size: {value} pt")
        elif key == "line_height":
            self.line_height_badge.set_text(f"{float(value):.2f}")
            self.status_lbl.set_text(f"Line height: {float(value):.2f}")
        elif key == "theme":
            self._load_current_theme()
        elif key in (
            "text_color",
            "blur_text_color",
            "lock_text_color",
            "blur_mode",
            "transparent",
            "theme_opacity",
            "opacity",
            "smoky_opacity",
            "smoky_darkness",
        ):
            self._sync_text_color_controls()
        elif key in ("cursor_shape", "cursor_blink"):
            self._sync_cursor_controls()
        elif key in ("padding", "gpu_acceleration", "tab_style", "snow_mode", "snow_fall", "check_updates"):
            self._sync_extra_controls()

    def _sync_extra_controls(self):
        self._syncing = True
        try:
            pad = int(self.settings.get("padding", DEFAULT_SETTINGS["padding"]))
            gpu = bool(self.settings.get("gpu_acceleration", False))
            snow_mode = self.settings.get("snow_mode", DEFAULT_SETTINGS["snow_mode"])
            snow_fall = bool(self.settings.get("snow_fall", DEFAULT_SETTINGS["snow_fall"]))
            check_updates = bool(self.settings.get("check_updates", DEFAULT_SETTINGS["check_updates"]))
            tab_style = self.settings.get("tab_style", DEFAULT_SETTINGS["tab_style"])
            self.padding_badge.set_text(f"{pad} px")
            self.gpu_switch.set_active(gpu)
            self.snow_fall_switch.set_active(snow_fall)
            self.snow_fall_switch.set_sensitive(snow_mode != "off")
            self.update_check_switch.set_active(check_updates)
            for mid, btn in self._snow_btns.items():
                if mid == snow_mode:
                    btn.add_css_class("active")
                else:
                    btn.remove_css_class("active")
            for sid, btn in self._tab_style_btns.items():
                if sid == tab_style:
                    btn.add_css_class("active")
                else:
                    btn.remove_css_class("active")
        finally:
            self._syncing = False

    def _on_snow_mode_clicked(self, mode_id):
        if self._syncing:
            return
        self._syncing = True
        try:
            self.settings.set("snow_mode", mode_id)
            self.status_lbl.set_text(f"Winter snow: {mode_id}")
        finally:
            self._syncing = False
        self._sync_extra_controls()

    def _on_snow_fall_toggled(self, switch, _pspec=None):
        if self._syncing:
            return
        enabled = bool(switch.get_active())
        self._syncing = True
        try:
            self.settings.set("snow_fall", enabled)
            self.status_lbl.set_text(
                "Falling snow: on" if enabled else "Falling snow: off (static)"
            )
        finally:
            self._syncing = False

    def _on_update_check_toggled(self, switch, _pspec=None):
        if self._syncing:
            return
        enabled = bool(switch.get_active())
        self._syncing = True
        try:
            self.settings.set("check_updates", enabled)
            self.status_lbl.set_text(
                "Update notifications: on" if enabled else "Update notifications: off"
            )
        finally:
            self._syncing = False

    def _on_tab_style_clicked(self, style_id):
        if self._syncing:
            return
        self._syncing = True
        try:
            self.settings.set("tab_style", style_id)
            self.status_lbl.set_text(f"Tab bar style: {style_id}")
        finally:
            self._syncing = False
        self._sync_extra_controls()

    def _step_padding(self, delta):
        current = int(self.settings.get("padding", DEFAULT_SETTINGS["padding"]))
        new_pad = max(0, min(24, current + delta))
        self._syncing = True
        try:
            self.settings.set("padding", new_pad)
            self.padding_badge.set_text(f"{new_pad} px")
            self.status_lbl.set_text(f"Padding: {new_pad} px")
        finally:
            self._syncing = False

    def _on_gpu_toggled(self, switch, _pspec=None):
        if self._syncing:
            return
        enabled = bool(switch.get_active())
        self._syncing = True
        try:
            self.settings.set("gpu_acceleration", enabled)
            self.status_lbl.set_text(
                "GPU acceleration enabled (restart TUXIXI to apply)"
                if enabled
                else "Low-RAM Cairo mode enabled (restart TUXIXI to apply)"
            )
        finally:
            self._syncing = False

    def _on_opacity_changed(self, scale):
        if self._syncing:
            return
        pct = int(round(scale.get_value()))
        val = round(max(0.35, min(1.0, pct / 100.0)), 2)
        self._syncing = True
        try:
            self.opacity_val_lbl.set_text(f"{pct}%")
            blur_mode = self.settings.get("blur_mode", "off")
            transparent = bool(self.settings.get("transparent", False))
            if blur_mode == "smoky":
                self.settings.set("smoky_opacity", val)
            elif transparent:
                self.settings.set("opacity", val)
            else:
                self.settings.set("theme_opacity", val)
            self.status_lbl.set_text(f"Opacity: {pct}%")
        finally:
            self._syncing = False

    def _on_smoky_darkness_changed(self, scale):
        if self._syncing:
            return
        darkness = int(round(scale.get_value()))
        self._syncing = True
        try:
            self.smoky_dark_lbl.set_text(f"{darkness}%")
            self.settings.set("smoky_darkness", darkness)
            self.status_lbl.set_text(f"Smoky darkness: {darkness}%")
        finally:
            self._syncing = False

    def _sync_cursor_controls(self):
        self._syncing = True
        try:
            shape = self.settings.get("cursor_shape", "block")
            blink = bool(self.settings.get("cursor_blink", True))
            for sid, btn in self._cursor_btns.items():
                if sid == shape:
                    btn.add_css_class("active")
                else:
                    btn.remove_css_class("active")
            self.cursor_blink_switch.set_active(blink)
        finally:
            self._syncing = False

    def _on_cursor_shape_clicked(self, shape_id):
        if self._syncing:
            return
        self._syncing = True
        try:
            self.settings.set("cursor_shape", shape_id)
            self.status_lbl.set_text(f"Cursor shape: {shape_id}")
        finally:
            self._syncing = False
        self._sync_cursor_controls()

    def _on_cursor_blink_toggled(self, switch, _pspec=None):
        if self._syncing:
            return
        blink = bool(switch.get_active())
        self._syncing = True
        try:
            self.settings.set("cursor_blink", blink)
            self.status_lbl.set_text("Cursor blink: on" if blink else "Cursor blink: off")
        finally:
            self._syncing = False
        self._sync_cursor_controls()

    # ------------------------------------------------------------------
    # Text color settings
    # ------------------------------------------------------------------
    def _is_blur_or_glass_mode(self):
        return bool(self.settings.get("transparent", False)) or self.settings.get(
            "blur_mode", "off"
        ) in ("static", "smoky")

    def _sync_text_color_controls(self):
        self._syncing = True
        try:
            theme_name = self.settings.get("theme", "Alacritty Dark")
            bg_hex, _theme_fg = THEMES.get(theme_name, ("#1D1F21", "#C5C8C6"))
            transparent = bool(self.settings.get("transparent", False))
            blur_mode = self.settings.get("blur_mode", "off")
            text_color = self.settings.get("text_color", "")
            blur_text_color = self.settings.get("blur_text_color", "")
            is_blur = transparent or blur_mode in ("static", "smoky")

            eff_fg = get_effective_fg_hex(
                theme_name,
                transparent=transparent,
                blur_mode=blur_mode,
                text_color=text_color,
                blur_text_color=blur_text_color,
            )
            self.active_fg_lbl.set_text(
                "Text Color (Blur / Glass)" if is_blur else "Text Color"
            )
            self._set_button_hex(self.active_fg_btn, eff_fg)
            self.lock_fg_check.set_active(
                bool(self.settings.get("lock_text_color", False))
            )

            self.opacity_row.set_visible(blur_mode != "static")
            if blur_mode == "smoky":
                pct = int(round(float(self.settings.get("smoky_opacity", DEFAULT_SETTINGS["smoky_opacity"])) * 100))
            elif transparent:
                pct = int(round(float(self.settings.get("opacity", DEFAULT_SETTINGS["opacity"])) * 100))
            else:
                pct = int(round(float(self.settings.get("theme_opacity", DEFAULT_SETTINGS["theme_opacity"])) * 100))
            self.opacity_scale.set_value(pct)
            self.opacity_val_lbl.set_text(f"{pct}%")

            is_smoky = blur_mode == "smoky"
            self.smoky_dark_row.set_visible(is_smoky)
            darkness = int(self.settings.get("smoky_darkness", DEFAULT_SETTINGS["smoky_darkness"]))
            self.smoky_dark_scale.set_value(darkness)
            self.smoky_dark_lbl.set_text(f"{darkness}%")

            preview_bg = "#14161D" if is_blur else bg_hex
            self._update_preview(preview_bg, eff_fg)
        finally:
            self._syncing = False

    def _on_lock_fg_toggled(self, check):
        if self._syncing:
            return
        locked = bool(check.get_active())
        self._syncing = True
        try:
            self.settings.set("lock_text_color", locked)
            if locked and not self.settings.get("text_color", ""):
                hex_col = self._get_button_hex(self.active_fg_btn)
                self.settings.set("text_color", hex_col)
            self.status_lbl.set_text(
                "Text color kept for all themes" if locked else "Text color follows each theme"
            )
        finally:
            self._syncing = False
        self._sync_text_color_controls()

    def _on_active_fg_picked(self):
        if self._syncing:
            return
        hex_col = self._get_button_hex(self.active_fg_btn)
        key = "blur_text_color" if self._is_blur_or_glass_mode() else "text_color"
        self._syncing = True
        try:
            self.settings.set(key, hex_col)
            self.status_lbl.set_text(f"Text color: {hex_col}")
        finally:
            self._syncing = False
        self._sync_text_color_controls()

    def _on_active_fg_reset(self, _btn):
        is_blur = self._is_blur_or_glass_mode()
        key = "blur_text_color" if is_blur else "text_color"
        self._syncing = True
        try:
            self.settings.set(key, "")
            if not is_blur:
                self.settings.set("lock_text_color", False)
            self.status_lbl.set_text("Text color reset to default")
        finally:
            self._syncing = False
        self._sync_text_color_controls()

    # ------------------------------------------------------------------
    # Color and custom theme logic
    # ------------------------------------------------------------------
    def _make_color_button(self, initial_hex, callback):
        rgba = Gdk.RGBA()
        rgba.parse(initial_hex)
        if hasattr(Gtk, "ColorDialogButton") and hasattr(Gtk, "ColorDialog"):
            dialog = Gtk.ColorDialog()
            btn = Gtk.ColorDialogButton(dialog=dialog)
            btn.set_rgba(rgba)
            btn.connect("notify::rgba", lambda _b, _p: callback())
            return btn
        btn = Gtk.ColorButton.new_with_rgba(rgba)
        btn.connect("color-set", lambda _b: callback())
        return btn

    def _get_button_hex(self, btn):
        return _rgba_to_hex(btn.get_rgba())

    def _set_button_hex(self, btn, hex_color):
        rgba = Gdk.RGBA()
        rgba.parse(hex_color)
        btn.set_rgba(rgba)

    def _load_current_theme(self):
        current = self.settings.get("theme", "Alacritty Dark")
        self._syncing = True
        try:
            self._highlight_active_theme(current)
            self._sync_inputs_from_theme(current)
        finally:
            self._syncing = False
        self._sync_text_color_controls()

    def _sync_inputs_from_theme(self, theme_name):
        bg_hex, fg_hex = THEMES.get(theme_name, ("#1D1F21", "#C5C8C6"))
        custom = is_custom_theme(theme_name)
        self._set_button_hex(self.bg_btn, bg_hex)
        self._set_button_hex(self.fg_btn, fg_hex)
        self.name_entry.set_text(theme_name if custom else "")
        self.delete_btn.set_sensitive(custom)
        self._update_preview(bg_hex, fg_hex)

    def _update_preview(self, bg_hex, fg_hex):
        self.bg_hex_lbl.set_text(bg_hex)
        self.fg_hex_lbl.set_text(fg_hex)
        font_family = self.settings.get("font", DEFAULT_SETTINGS["font"])
        font_size = self.settings.get("font_size", DEFAULT_SETTINGS["font_size"])

        safe_family = font_family.replace("\\", "\\\\").replace('"', '\\"')
        preview_pt = max(9, min(20, int(font_size)))
        css = (
            f".tuxixi-studio-preview {{"
            f"  background-color: {bg_hex};"
            f"  color: {fg_hex};"
            f"  border-radius: 7px;"
            f"  padding: 10px 12px;"
            f'  font-family: "{safe_family}", Monospace;'
            f"  font-size: {preview_pt}pt;"
            f"  border: 1px solid alpha({fg_hex}, 0.18);"
            f"}}"
        )
        if hasattr(self._preview_css, "load_from_string"):
            self._preview_css.load_from_string(css)
        else:
            self._preview_css.load_from_data(css.encode("utf-8"))

    def _on_color_picked(self):
        if self._syncing:
            return
        bg_hex = self._get_button_hex(self.bg_btn)
        fg_hex = self._get_button_hex(self.fg_btn)
        self._update_preview(bg_hex, fg_hex)

    def _on_save_clicked(self, _btn):
        name = self.name_entry.get_text().strip()
        if not name:
            self.status_lbl.set_text("Please enter a theme name first.")
            self.name_entry.grab_focus()
            return

        bg_hex = self._get_button_hex(self.bg_btn)
        fg_hex = self._get_button_hex(self.fg_btn)

        if save_custom_theme(name, bg_hex, fg_hex):
            self._syncing = True
            try:
                self.settings.set("theme", name, force=True)
                self._rebuild_theme_list()
                self._sync_inputs_from_theme(name)
                self.status_lbl.set_text(f"Saved & applied: {name}")
            finally:
                self._syncing = False
        else:
            self.status_lbl.set_text("Could not save theme.")

    def _on_delete_clicked(self, _btn):
        name = self.settings.get("theme", "")
        if not is_custom_theme(name):
            return
        if delete_custom_theme(name):
            fallback = "Alacritty Dark"
            self._syncing = True
            try:
                self.settings.set("theme", fallback)
                self._rebuild_theme_list()
                self._sync_inputs_from_theme(fallback)
                self.status_lbl.set_text(f"Deleted custom theme: {name}")
            finally:
                self._syncing = False

class TuxixiTabItem(Gtk.Box):
    def __init__(self, title, on_select, on_close):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.add_css_class("tuxixi-tab")
        self.set_hexpand(True)
        self._on_select = on_select
        self._on_close = on_close
        self._last_title = title
        self._last_tooltip = None
        self._is_active = False
        self._hovered = False
        self._tab_style = "minimal"

        # Left spacer balances the right close button so the title stays centered
        self._left_spacer = Gtk.Box()
        self._left_spacer.set_size_request(18, 1)
        self.append(self._left_spacer)

        self.label = Gtk.Label(label=title)
        self.label.add_css_class("tuxixi-tab-title")
        self.label.set_hexpand(True)
        self.label.set_halign(Gtk.Align.CENTER)
        self.label.set_ellipsize(Pango.EllipsizeMode.END)
        self.label.set_max_width_chars(32)
        self.append(self.label)

        self.close_btn = Gtk.Button(label="×")
        self.close_btn.add_css_class("tuxixi-tab-close")
        self.close_btn.set_can_focus(False)
        self.close_btn.set_opacity(0.0)
        self.close_btn.connect("clicked", self._on_close_clicked)
        self.append(self.close_btn)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self._on_enter)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        click = Gtk.GestureClick()
        click.set_button(0)
        click.connect("pressed", self._on_pressed)
        self.add_controller(click)

    def detach(self):
        self._on_select = None
        self._on_close = None

    def _on_close_clicked(self, _btn):
        if self._on_close:
            self._on_close()

    def set_title(self, title, tooltip=None):
        tip = tooltip or title
        if title != self._last_title:
            self._last_title = title
            self.label.set_text(title)
        if tip != self._last_tooltip:
            self._last_tooltip = tip
            self.set_tooltip_text(tip)

    def _sync_close_opacity(self):
        if self._hovered:
            self.close_btn.set_opacity(1.0)
        elif self._is_active and self._tab_style == "minimal":
            self.close_btn.set_opacity(0.75)
        else:
            self.close_btn.set_opacity(0.0)

    def set_tab_style(self, style):
        self._tab_style = "classic" if style == "classic" else "minimal"
        if self._tab_style == "classic":
            self.set_hexpand(False)
            self._left_spacer.set_visible(False)
            self.label.set_hexpand(False)
            self.label.set_halign(Gtk.Align.START)
            self.label.set_max_width_chars(20)
        else:
            self.set_hexpand(True)
            self._left_spacer.set_visible(True)
            self.label.set_hexpand(True)
            self.label.set_halign(Gtk.Align.CENTER)
            self.label.set_max_width_chars(32)
        self._sync_close_opacity()

    def _on_enter(self, _controller, _x, _y):
        self._hovered = True
        self._sync_close_opacity()

    def _on_leave(self, _controller):
        self._hovered = False
        self._sync_close_opacity()

    def _on_pressed(self, gesture, _n_press, x, y):
        button = gesture.get_current_button()
        if button == 2:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            if self._on_close:
                self._on_close()
            return
        if button == 1:
            ok, bounds = self.close_btn.compute_bounds(self)
            if (
                ok
                and bounds.origin.x <= x <= bounds.origin.x + bounds.size.width
                and bounds.origin.y <= y <= bounds.origin.y + bounds.size.height
            ):
                return
            if self._on_select:
                self._on_select()

    def set_active(self, active):
        self._is_active = bool(active)
        if self._is_active:
            self.add_css_class("active")
        else:
            self.remove_css_class("active")
        self._sync_close_opacity()


class TuxixiPaneContainer(Gtk.Box):
    """Manages a single terminal or a recursive Gtk.Paned split tree inside each tab."""

    def __init__(
        self,
        settings_manager,
        initial_cwd=None,
        command_argv=None,
        on_terminal_created=None,
        on_state_changed=None,
        on_empty=None,
        terminal_factory=None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.settings = settings_manager
        self._on_terminal_created = on_terminal_created
        self._on_state_changed = on_state_changed
        self._on_empty = on_empty
        self._terminal_factory = terminal_factory or (
            lambda mgr, cwd, cmd=None: TuxixiTerminal(
                settings_manager=mgr, initial_cwd=cwd, command_argv=cmd
            )
        )

        self._panes = []
        self._active_pane = None
        self._root_widget = None

        first_pane = self._create_pane(cwd=initial_cwd, command_argv=command_argv)
        self._root_widget = first_pane
        self.append(first_pane)
        self.set_active_pane(first_pane, grab_focus=False)

    @property
    def active_pane(self):
        return self._active_pane

    @property
    def panes(self):
        return list(self._panes)

    @property
    def pane_count(self):
        return len(self._panes)

    def _create_pane(self, cwd=None, command_argv=None):
        if command_argv is not None:
            pane = self._terminal_factory(self.settings, cwd, command_argv)
        else:
            pane = self._terminal_factory(self.settings, cwd)
        pane.set_hexpand(True)
        pane.set_vexpand(True)
        self._panes.append(pane)
        if self._on_terminal_created:
            self._on_terminal_created(self, pane)
        return pane

    def _update_pane_styles(self):
        multi = len(self._panes) > 1
        for pane in self._panes:
            if not multi:
                pane.remove_css_class("tuxixi-pane-active")
                pane.remove_css_class("tuxixi-pane-inactive")
            elif pane is self._active_pane:
                pane.add_css_class("tuxixi-pane-active")
                pane.remove_css_class("tuxixi-pane-inactive")
            else:
                pane.remove_css_class("tuxixi-pane-active")
                pane.add_css_class("tuxixi-pane-inactive")

    def set_active_pane(self, pane, grab_focus=True):
        if pane not in self._panes:
            return
        self._active_pane = pane
        self._update_pane_styles()
        if grab_focus:
            pane.grab_terminal_focus()
        if self._on_state_changed:
            self._on_state_changed(self)

    def grab_active_focus(self):
        if self._active_pane is not None:
            self._active_pane.grab_terminal_focus()

    def split_pane(self, target_pane=None, direction="horizontal"):
        """Split the active (or target) pane horizontally (left/right) or vertically (top/bottom)."""
        target = target_pane or self._active_pane
        if target is None or target not in self._panes:
            return None

        orientation = (
            Gtk.Orientation.VERTICAL
            if direction == "vertical"
            else Gtk.Orientation.HORIZONTAL
        )
        parent = target.get_parent()
        if parent is None:
            return None

        alloc_size = (
            target.get_height()
            if orientation == Gtk.Orientation.VERTICAL
            else target.get_width()
        )
        new_pane = self._create_pane(cwd=target.get_current_cwd())

        paned = Gtk.Paned(orientation=orientation)
        paned.set_hexpand(True)
        paned.set_vexpand(True)
        paned.set_wide_handle(False)
        paned.set_resize_start_child(True)
        paned.set_resize_end_child(True)
        paned.set_shrink_start_child(True)
        paned.set_shrink_end_child(True)

        if parent is self:
            self.remove(target)
            paned.set_start_child(target)
            paned.set_end_child(new_pane)
            self.append(paned)
            self._root_widget = paned
        elif isinstance(parent, Gtk.Paned):
            old_pos = parent.get_position()
            was_start = parent.get_start_child() is target
            if was_start:
                parent.set_start_child(None)
            else:
                parent.set_end_child(None)

            paned.set_start_child(target)
            paned.set_end_child(new_pane)

            if was_start:
                parent.set_start_child(paned)
            else:
                parent.set_end_child(paned)
            if old_pos > 0:
                parent.set_position(old_pos)
        else:
            self._panes.remove(new_pane)
            new_pane.cleanup()
            return None

        if alloc_size > 1:
            paned.set_position(alloc_size // 2)
        else:
            def _apply_half_position():
                size = (
                    paned.get_height()
                    if orientation == Gtk.Orientation.VERTICAL
                    else paned.get_width()
                )
                if size > 1:
                    paned.set_position(size // 2)
                return False

            GLib.idle_add(_apply_half_position)

        self.set_active_pane(new_pane, grab_focus=True)
        GLib.idle_add(self._ensure_pane_focus, new_pane)
        return new_pane

    def _ensure_pane_focus(self, pane):
        if pane is self._active_pane and pane in self._panes:
            pane.grab_terminal_focus()
        return False

    def _find_leaf(self, widget, prefer_end=False):
        node = widget
        while isinstance(node, Gtk.Paned):
            first = node.get_end_child() if prefer_end else node.get_start_child()
            second = node.get_start_child() if prefer_end else node.get_end_child()
            node = first or second
        return node if node in self._panes else None

    def close_pane(self, target_pane=None):
        """Close a pane. Returns True when no panes remain in the tab."""
        target = target_pane or self._active_pane
        if target is None or target not in self._panes:
            return False

        was_active = target is self._active_pane
        self._panes.remove(target)
        parent = target.get_parent()
        target.cleanup()

        if not self._panes:
            if parent is self:
                self.remove(target)
            self._root_widget = None
            self._active_pane = None
            if self._on_empty:
                self._on_empty(self)
            return True

        next_pane = None
        if isinstance(parent, Gtk.Paned):
            sibling = (
                parent.get_end_child()
                if parent.get_start_child() is target
                else parent.get_start_child()
            )
            parent.set_start_child(None)
            parent.set_end_child(None)

            grandparent = parent.get_parent()
            if grandparent is self:
                self.remove(parent)
                if sibling is not None:
                    self.append(sibling)
                self._root_widget = sibling
            elif isinstance(grandparent, Gtk.Paned):
                gp_pos = grandparent.get_position()
                was_start = grandparent.get_start_child() is parent
                if was_start:
                    grandparent.set_start_child(None)
                    grandparent.set_start_child(sibling)
                else:
                    grandparent.set_end_child(None)
                    grandparent.set_end_child(sibling)
                if gp_pos > 0:
                    grandparent.set_position(gp_pos)

            if sibling is not None:
                next_pane = self._find_leaf(sibling, prefer_end=False)

        if was_active or self._active_pane not in self._panes:
            if next_pane is None:
                next_pane = self._panes[-1]
            self.set_active_pane(next_pane, grab_focus=True)
            GLib.idle_add(self._ensure_pane_focus, next_pane)
        else:
            self._update_pane_styles()
            if self._on_state_changed:
                self._on_state_changed(self)

        GLib.idle_add(lambda: (trim_memory(), False)[1])
        return False

    def focus_direction(self, direction):
        """Move focus from the active pane to the neighboring pane in the given direction."""
        if len(self._panes) <= 1 or self._active_pane is None:
            return False

        target = self._find_neighbor_by_geometry(direction)
        if target is None:
            target = self._find_neighbor_by_tree(direction)

        if target is not None and target is not self._active_pane:
            self.set_active_pane(target, grab_focus=True)
            return True
        return False

    def _find_neighbor_by_geometry(self, direction):
        ok, active_rect = self._active_pane.compute_bounds(self)
        if not ok or active_rect.size.width <= 0 or active_rect.size.height <= 0:
            return None

        ax1 = active_rect.origin.x
        ay1 = active_rect.origin.y
        ax2 = ax1 + active_rect.size.width
        ay2 = ay1 + active_rect.size.height
        acx = (ax1 + ax2) / 2.0
        acy = (ay1 + ay2) / 2.0

        best = None
        best_score = None
        tol = 8.0

        for candidate in self._panes:
            if candidate is self._active_pane:
                continue
            c_ok, rect = candidate.compute_bounds(self)
            if not c_ok or rect.size.width <= 0 or rect.size.height <= 0:
                continue

            bx1 = rect.origin.x
            by1 = rect.origin.y
            bx2 = bx1 + rect.size.width
            by2 = by1 + rect.size.height
            bcx = (bx1 + bx2) / 2.0
            bcy = (by1 + by2) / 2.0

            if direction == "right":
                if not (bcx > acx and bx1 >= ax2 - tol):
                    continue
                primary = max(0.0, bx1 - ax2)
                secondary = 0.0 if (by1 <= acy <= by2) else abs(bcy - acy)
            elif direction == "left":
                if not (bcx < acx and bx2 <= ax1 + tol):
                    continue
                primary = max(0.0, ax1 - bx2)
                secondary = 0.0 if (by1 <= acy <= by2) else abs(bcy - acy)
            elif direction == "down":
                if not (bcy > acy and by1 >= ay2 - tol):
                    continue
                primary = max(0.0, by1 - ay2)
                secondary = 0.0 if (bx1 <= acx <= bx2) else abs(bcx - acx)
            elif direction == "up":
                if not (bcy < acy and by2 <= ay1 + tol):
                    continue
                primary = max(0.0, ay1 - by2)
                secondary = 0.0 if (bx1 <= acx <= bx2) else abs(bcx - acx)
            else:
                return None

            score = (primary, secondary)
            if best_score is None or score < best_score:
                best_score = score
                best = candidate

        return best

    def _find_neighbor_by_tree(self, direction):
        want_orientation = (
            Gtk.Orientation.HORIZONTAL
            if direction in ("left", "right")
            else Gtk.Orientation.VERTICAL
        )
        want_end_branch = direction in ("right", "down")

        node = self._active_pane
        while node is not None and node is not self:
            parent = node.get_parent()
            if isinstance(parent, Gtk.Paned) and parent.get_orientation() == want_orientation:
                if want_end_branch and parent.get_start_child() is node:
                    sibling = parent.get_end_child()
                    return self._find_leaf(sibling, prefer_end=False)
                if not want_end_branch and parent.get_end_child() is node:
                    sibling = parent.get_start_child()
                    return self._find_leaf(sibling, prefer_end=True)
            node = parent
        return None

    def resize_direction(self, direction, step=40):
        """Move the nearest matching split divider in the given direction."""
        if len(self._panes) <= 1 or self._active_pane is None:
            return False

        want_orientation = (
            Gtk.Orientation.HORIZONTAL
            if direction in ("left", "right")
            else Gtk.Orientation.VERTICAL
        )
        node = self._active_pane
        target_paned = None
        while node is not None and node is not self:
            parent = node.get_parent()
            if isinstance(parent, Gtk.Paned) and parent.get_orientation() == want_orientation:
                target_paned = parent
                break
            node = parent

        if target_paned is None:
            return False

        total = (
            target_paned.get_allocated_width()
            if want_orientation == Gtk.Orientation.HORIZONTAL
            else target_paned.get_allocated_height()
        )
        if total <= 0:
            return False

        pos = target_paned.get_position()
        if pos <= 0:
            pos = total // 2

        delta = -step if direction in ("left", "up") else step
        min_pane = min(80, total // 4)
        new_pos = max(min_pane, min(total - min_pane, pos + delta))
        if new_pos != pos:
            target_paned.set_position(int(new_pos))
        return True

    def cleanup(self):
        self._on_terminal_created = None
        self._on_state_changed = None
        self._on_empty = None
        for pane in list(self._panes):
            pane.cleanup()
        self._panes.clear()
        self._active_pane = None
        self._root_widget = None


class WinterSnowDrift(Gtk.DrawingArea):
    """Lightweight Cairo snowbank (cached surface) with optional ultra-light 20 FPS snowfall."""

    def __init__(self):
        super().__init__()
        self._enabled = False
        self._falling = True
        self._window_active = True
        self._timer_id = None
        self._tick = 0.0
        self._cached_size = (0, 0)
        self._cached_bank_surface = None
        self._cached_front = ()
        self._flakes = self._init_flakes(24)

        self.set_content_height(54)
        self.set_hexpand(True)
        self.set_valign(Gtk.Align.END)
        self.set_can_target(False)
        self.set_draw_func(self._on_draw)

    @staticmethod
    def _hash01(seed):
        n = ((seed * 2654435761) ^ (seed >> 7)) & 0xFFFFFFFF
        n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0

    def _init_flakes(self, count):
        flakes = []
        for k in range(count):
            rx = self._hash01(2100 + k * 7)
            ry = self._hash01(2101 + k * 7)
            rs = self._hash01(2102 + k * 7)
            rp = self._hash01(2103 + k * 7)
            is_crystal = (k % 2 == 0)
            # [x_norm, y_norm, radius, speed_y_norm, phase, is_crystal]
            flakes.append([
                rx,
                ry,
                (1.3 + rs * 0.9) if is_crystal else (0.7 + rs * 0.8),
                0.0065 + rs * 0.0070,
                rp * math.tau,
                is_crystal,
            ])
        return flakes

    def _sync_timer(self):
        should_run = self._enabled and self._falling and self._window_active
        if should_run:
            if self._timer_id is None:
                self._timer_id = GLib.timeout_add(50, self._on_tick)
        else:
            if self._timer_id is not None:
                GLib.source_remove(self._timer_id)
                self._timer_id = None

    def set_snow_state(self, enabled, falling):
        self._enabled = bool(enabled)
        self._falling = bool(falling)
        self.set_visible(self._enabled)
        target_h = 54 if self._falling else 20
        if self.get_content_height() != target_h:
            self.set_content_height(target_h)
            self._cached_size = (0, 0)
            self._cached_bank_surface = None
        self._sync_timer()
        if self._enabled:
            self.queue_draw()

    def set_window_active(self, active):
        self._window_active = bool(active)
        self._sync_timer()

    def cleanup(self):
        self._enabled = False
        self._sync_timer()
        self._cached_bank_surface = None

    def _on_tick(self):
        if not (self._enabled and self._falling and self._window_active):
            self._timer_id = None
            return False
        self._tick += 0.07
        for f in self._flakes:
            f[1] += f[3]
            if f[1] > 1.0:
                f[1] -= 1.0
                f[0] = (f[0] + 0.13) % 1.0
        self.queue_draw()
        return True

    @staticmethod
    def _smooth_edge(x, width, margin=26.0):
        t = min(1.0, x / margin, (width - x) / margin)
        if t <= 0.0:
            return 0.0
        return t * t * (3.0 - 2.0 * t)

    def _build_snow_profile(self, width, height, base_h, seed_offset, mound_spacing, max_mound_h):
        mounds = []
        idx = 0
        cx = -mound_spacing * 0.35
        while cx < width + mound_spacing:
            r1 = self._hash01(seed_offset + idx * 3 + 1)
            r2 = self._hash01(seed_offset + idx * 3 + 2)
            r3 = self._hash01(seed_offset + idx * 3 + 3)
            radius = mound_spacing * (0.68 + r1 * 0.62)
            amp = max_mound_h * (0.40 + r2 * 0.60)
            mounds.append((cx + (r3 - 0.5) * mound_spacing * 0.40, radius, amp))
            cx += mound_spacing * (0.62 + r1 * 0.42)
            idx += 1

        points = []
        step = 2
        for x in range(0, width + step, step):
            px = min(x, width)
            edge = self._smooth_edge(px, width)
            # Smooth-max blend of plump cosine snow pillows (soft, realistic drifts)
            pillows = 0.0
            for mx, mr, ma in mounds:
                d = abs(px - mx)
                if d < mr:
                    val = ma * 0.5 * (1.0 + math.cos(math.pi * d / mr))
                    # Smooth union avoids sharp valley creases
                    pillows = max(pillows, val) + min(pillows, val) * 0.14
            # Very soft wind-sculpted surface undulation
            soft_rip = math.sin(px * 0.085 + seed_offset) * 0.45
            snow_h = max(0.0, (base_h + pillows + soft_rip) * edge)
            points.append((px, height - snow_h))
        return points, mounds

    def _trace_drift_path(self, cr, width, height, points):
        cr.new_path()
        cr.move_to(0, height)
        for px, py in points:
            cr.line_to(px, py)
        cr.line_to(width, height)
        cr.close_path()

    def _paint_drift_layer(
        self, cr, width, height, points, mounds,
        top_rgba, mid_rgba, bot_rgba, glow=False, radial_shade=False,
    ):
        if glow and len(points) > 2:
            # Soft atmospheric snow-edge frost glow (no harsh cutout edge)
            for lw, alpha in ((5.0, 0.09), (2.4, 0.18)):
                cr.new_path()
                cr.move_to(points[0][0], points[0][1])
                for px, py in points[1:]:
                    cr.line_to(px, py)
                cr.set_source_rgba(0.90, 0.96, 1.0, alpha)
                cr.set_line_width(lw)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.stroke()

        self._trace_drift_path(cr, width, height, points)
        min_y = min(py for _, py in points)
        grad = cairo.LinearGradient(0, min_y, 0, height)
        grad.add_color_stop_rgba(0.0, *top_rgba)
        grad.add_color_stop_rgba(0.52, *mid_rgba)
        grad.add_color_stop_rgba(1.0, *bot_rgba)
        cr.set_source(grad)
        cr.fill()

        if radial_shade and mounds:
            # Subtle 3D pillowy crown highlights and soft ice-blue crevices clipped to snowbank
            cr.save()
            self._trace_drift_path(cr, width, height, points)
            cr.clip()
            for mx, mr, ma in mounds:
                if mx < -mr or mx > width + mr:
                    continue
                cy = height - ma * 0.65 - 3.5
                rg = cairo.RadialGradient(mx, cy - 2.0, 1.0, mx, cy + 4.0, mr * 0.95)
                rg.add_color_stop_rgba(0.0, 1.0, 1.0, 1.0, 0.55)
                rg.add_color_stop_rgba(0.60, 0.95, 0.98, 1.0, 0.14)
                rg.add_color_stop_rgba(1.0, 0.88, 0.94, 1.0, 0.0)
                cr.set_source(rg)
                cr.rectangle(mx - mr, min_y - 2, mr * 2, height - min_y + 4)
                cr.fill()

            # Soft scattered snow-crystal micro-glints near sunlit tops
            n_pts = len(points)
            for k in range(max(12, width // 34)):
                r1 = self._hash01(5100 + k * 5)
                r2 = self._hash01(5101 + k * 5)
                r3 = self._hash01(5102 + k * 5)
                idx = min(n_pts - 2, max(1, int(r1 * (n_pts - 2))))
                px, py = points[idx]
                depth = height - py
                if depth < 4.0:
                    continue
                gy = py + 1.5 + r2 * min(depth - 2.5, 6.0)
                cr.arc(px + (r3 - 0.5) * 3.0, gy, 0.6 + r3 * 0.75, 0, math.tau)
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.55 + r2 * 0.40)
                cr.fill()
            cr.restore()

    def _ensure_cached_bank(self, width, height):
        if self._cached_size == (width, height) and self._cached_bank_surface is not None:
            return
        self._cached_size = (width, height)
        back_pts, back_mounds = self._build_snow_profile(
            width, height, base_h=4.6, seed_offset=101,
            mound_spacing=64.0, max_mound_h=6.2,
        )
        front_pts, front_mounds = self._build_snow_profile(
            width, height, base_h=3.0, seed_offset=307,
            mound_spacing=44.0, max_mound_h=5.0,
        )
        self._cached_front = front_pts

        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        scr = cairo.Context(surf)
        # 1. Soft frosty background snowdrift (pale snow-blue, blends seamlessly)
        self._paint_drift_layer(
            scr, width, height, back_pts, back_mounds,
            top_rgba=(0.88, 0.94, 1.0, 0.80),
            mid_rgba=(0.80, 0.88, 0.97, 0.76),
            bot_rgba=(0.72, 0.82, 0.94, 0.74),
            glow=True, radial_shade=False,
        )
        # 2. Lush foreground piled snowdrift with 3D pillow shading & soft snow glow
        self._paint_drift_layer(
            scr, width, height, front_pts, front_mounds,
            top_rgba=(1.0, 1.0, 1.0, 0.99),
            mid_rgba=(0.95, 0.98, 1.0, 0.98),
            bot_rgba=(0.82, 0.89, 0.97, 0.97),
            glow=True, radial_shade=True,
        )
        self._cached_bank_surface = surf

    def _draw_crystal(self, cr, fx, fy, arm, angle, alpha):
        """Draw a real 6-arm branched snowflake crystal (❄)."""
        cr.set_source_rgba(0.97, 0.99, 1.0, alpha)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(max(0.65, arm * 0.22))
        branch_pos = arm * 0.58
        branch_len = arm * 0.36
        for a in range(6):
            ang = a * (math.pi / 3.0) + angle
            ca = math.cos(ang)
            sa = math.sin(ang)
            # Main spoke
            cr.move_to(fx, fy)
            cr.line_to(fx + ca * arm, fy + sa * arm)
            # Tiny V-branches near the tip when large enough
            if arm >= 2.1:
                bx = fx + ca * branch_pos
                by = fy + sa * branch_pos
                for side in (-0.65, 0.65):
                    bang = ang + side
                    cr.move_to(bx, by)
                    cr.line_to(bx + math.cos(bang) * branch_len, by + math.sin(bang) * branch_len)
        cr.stroke()

    def _draw_falling_flakes(self, cr, width, height):
        usable_h = max(14.0, height - 7.0)
        for x_norm, y_norm, rad, _spd, phase, is_crystal in self._flakes:
            fx = x_norm * width + math.sin(self._tick + phase) * 10.0
            if fx < 6.0 or fx > width - 6.0:
                continue
            fy = y_norm * usable_h
            fade_in = min(1.0, fy / 18.0)
            fade_out = min(1.0, max(0.0, (usable_h - fy) / 11.0))
            alpha = fade_in * fade_out * (0.62 if is_crystal else 0.52)
            if alpha <= 0.03:
                continue
            if is_crystal:
                self._draw_crystal(cr, fx, fy, rad + 0.95, phase + self._tick * 0.30, min(0.92, alpha * 1.25))
            else:
                cr.arc(fx, fy, rad, 0, math.tau)
                cr.set_source_rgba(0.97, 0.99, 1.0, alpha)
                cr.fill()

    def _draw_static_snowflakes(self, cr, width, height, front_points):
        n_pts = len(front_points)
        if n_pts < 6:
            return
        flake_count = max(12, width // 42)
        for k in range(flake_count):
            rx = self._hash01(1400 + k * 5)
            ry = self._hash01(1401 + k * 5)
            rs = self._hash01(1402 + k * 5)
            fx = 18.0 + rx * max(1.0, width - 36.0)
            idx = min(n_pts - 1, max(0, int(fx // 2)))
            crest_y = front_points[idx][1]
            fy = max(3.0, crest_y - 2.5 - ry * max(2.0, crest_y - 5.0))
            if k % 2 == 0 and fy > 4.0:
                self._draw_crystal(cr, fx, fy, 2.4 + rs * 1.2, rs, 0.65 + rs * 0.25)
            else:
                cr.arc(fx, fy, 0.75 + rs * 0.95, 0, math.tau)
                cr.set_source_rgba(0.97, 0.99, 1.0, 0.45 + rs * 0.40)
                cr.fill()

    def _on_draw(self, _area, cr, width, height):
        if width <= 0 or height <= 0:
            return
        self._ensure_cached_bank(width, height)

        if self._falling:
            self._draw_falling_flakes(cr, width, height)

        if self._cached_bank_surface is not None:
            cr.set_source_surface(self._cached_bank_surface, 0, 0)
            cr.paint()

        if not self._falling:
            self._draw_static_snowflakes(cr, width, height, self._cached_front)


class TuxixiWindow(Gtk.ApplicationWindow):
    def __init__(self, app, settings_manager, cwd=None, command_argv=None):
        win_w = int(settings_manager.get("window_width", DEFAULT_SETTINGS["window_width"]))
        win_h = int(settings_manager.get("window_height", DEFAULT_SETTINGS["window_height"]))
        super().__init__(
            application=app,
            title="TUXIXI",
            default_width=win_w,
            default_height=win_h,
        )
        self.app = app
        self.settings = settings_manager
        self._tabs = []
        self._uid_seq = 0
        self._settings_handler_id = None
        self._studio_dialog = None
        self._confirm_dialog = None
        self._force_closing = False
        self._is_closed = False
        self._wallpaper_pic = None
        self._current_wallpaper_sig = None
        self._wallpaper_initialized = False
        self._wallpaper_loading = False
        self._last_wallpaper_check = 0.0
        self._last_win_title = "TUXIXI"
        self._title_debounce_id = None
        self._update_check_timer_id = None
        self._available_update_ver = None
        self._available_update_cmd = None
        self.add_css_class("tuxixi-main-window")

        self.overlay = Gtk.Overlay()
        self.set_child(self.overlay)

        self.static_bg_container = Gtk.Box()
        self.static_bg_container.set_hexpand(True)
        self.static_bg_container.set_vexpand(True)
        self.static_bg_container.set_can_target(False)
        self.static_bg_container.set_visible(False)
        self.static_bg_container.add_css_class("tuxixi-static-blur-fallback")
        self.overlay.set_child(self.static_bg_container)

        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root_box.set_hexpand(True)
        root_box.set_vexpand(True)
        self.overlay.add_overlay(root_box)

        self.tabbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.tabbar.add_css_class("tuxixi-tabbar")

        self.tabs_scroller = Gtk.ScrolledWindow()
        self.tabs_scroller.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        self.tabs_scroller.set_hexpand(True)
        self.tabs_scroller.set_propagate_natural_width(False)

        self.tabs_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.tabs_box.set_homogeneous(True)
        self.tabs_box.set_hexpand(True)
        self.tabs_box.set_visible(False)
        self.tabs_scroller.set_child(self.tabs_box)

        scroll_ctrl = Gtk.EventControllerScroll.new(
            Gtk.EventControllerScrollFlags.BOTH_AXES
        )
        scroll_ctrl.connect("scroll", self._on_tabbar_scroll)
        self.tabs_scroller.add_controller(scroll_ctrl)

        self.tabbar.append(self.tabs_scroller)

        self.add_tab_btn = Gtk.Button(label="+")
        self.add_tab_btn.add_css_class("tuxixi-tab-add")
        self.add_tab_btn.set_can_focus(False)
        self.add_tab_btn.set_tooltip_text("New Tab (Ctrl+Shift+Enter)")
        self.add_tab_btn.connect("clicked", self._on_add_tab_clicked)
        self.tabbar.append(self.add_tab_btn)

        # Split pane button (◫ — Left-click: side by side, Right-click: top/bottom)
        self.split_btn = Gtk.Button(label="◫")
        self.split_btn.add_css_class("tuxixi-tab-add")
        self.split_btn.set_can_focus(False)
        self.split_btn.set_tooltip_text(
            "Split Right (Ctrl+Shift+D) · Right-click: Split Down (Ctrl+Shift+E)"
        )
        self.split_btn.connect("clicked", self._on_split_btn_clicked)
        split_rclick = Gtk.GestureClick()
        split_rclick.set_button(3)
        split_rclick.connect("pressed", self._on_split_btn_right_clicked)
        self.split_btn.add_controller(split_rclick)
        self.tabbar.append(self.split_btn)

        # Visual Theme & Font Studio button (◈)
        self.theme_studio_btn = Gtk.Button(label="◈")
        self.theme_studio_btn.add_css_class("tuxixi-tab-add")
        self.theme_studio_btn.set_can_focus(False)
        self.theme_studio_btn.set_tooltip_text("Theme & Font Studio (Ctrl+Shift+P)")
        self.theme_studio_btn.connect("clicked", lambda _b: self.open_theme_studio())
        self.tabbar.append(self.theme_studio_btn)

        self.blur_badge = Gtk.Label(label="")
        self.blur_badge.add_css_class("tuxixi-blur-badge")
        self.blur_badge.set_visible(False)
        self.tabbar.append(self.blur_badge)

        root_box.append(self.tabbar)

        # Slim dismissible update bar (hidden until a newer version is detected)
        self.update_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.update_bar.add_css_class("tuxixi-update-bar")
        self.update_bar.set_visible(False)

        self.update_bar_label = Gtk.Label(label="", xalign=0)
        self.update_bar_label.add_css_class("tuxixi-update-label")
        self.update_bar_label.set_hexpand(True)
        self.update_bar_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.update_bar.append(self.update_bar_label)

        self.update_copy_btn = Gtk.Button(label="Copy")
        self.update_copy_btn.add_css_class("tuxixi-update-copy")
        self.update_copy_btn.set_can_focus(False)
        self.update_copy_btn.connect("clicked", self._on_update_copy_clicked)
        self.update_bar.append(self.update_copy_btn)

        update_close_btn = Gtk.Button(label="×")
        update_close_btn.add_css_class("tuxixi-tab-close")
        update_close_btn.set_can_focus(False)
        update_close_btn.set_tooltip_text("Dismiss")
        update_close_btn.connect("clicked", self._on_update_dismiss_clicked)
        self.update_bar.append(update_close_btn)

        root_box.append(self.update_bar)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.stack.set_hexpand(True)
        self.stack.set_vexpand(True)
        root_box.append(self.stack)

        self.snow_drift = WinterSnowDrift()
        self.overlay.add_overlay(self.snow_drift)
        self._sync_snow_overlay()

        self._settings_handler_id = self.settings.connect(
            "settings-changed", self._on_settings_changed
        )
        self.connect("notify::is-active", self._on_window_active_changed)
        self.connect("close-request", self._on_close_request)

        self.add_tab(cwd=cwd, command_argv=command_argv)
        self._apply_blur_state()

        if (
            self.settings.get("check_updates", True)
            and not getattr(self.app, "_update_checked_this_session", False)
        ):
            self.app._update_checked_this_session = True
            self._update_check_timer_id = GLib.timeout_add_seconds(
                2, self._start_update_check
            )

    def _start_update_check(self):
        self._update_check_timer_id = None
        if self._is_closed or not self.settings.get("check_updates", True):
            return False

        import threading

        def _worker():
            try:
                from updater import check_update_available

                result = check_update_available(current_version=APP_VERSION)
            except Exception:
                result = None
            if result is not None:
                latest_ver, update_cmd = result
                GLib.idle_add(self._show_update_bar, latest_ver, update_cmd)

        threading.Thread(target=_worker, daemon=True).start()
        return False

    def _show_update_bar(self, latest_ver, update_cmd):
        if self._is_closed or not self.settings.get("check_updates", True):
            return False
        dismissed = self.settings.get("dismissed_update_version", "")
        if dismissed == latest_ver:
            return False
        self._available_update_ver = latest_ver
        self._available_update_cmd = update_cmd
        self.update_bar_label.set_text(
            f"◆ TUXIXI v{latest_ver} is available — update with: {update_cmd}"
        )
        self.update_copy_btn.set_label("Copy")
        self.update_bar.set_visible(True)
        return False

    def _on_update_copy_clicked(self, _btn):
        if not self._available_update_cmd:
            return
        try:
            clipboard = self.get_clipboard()
            if clipboard is not None:
                clipboard.set(self._available_update_cmd)
                self.update_copy_btn.set_label("Copied!")
                GLib.timeout_add(
                    1500,
                    lambda: (
                        self.update_copy_btn.set_label("Copy")
                        if not self._is_closed
                        else None,
                        False,
                    )[1],
                )
        except Exception:
            pass

    def _on_update_dismiss_clicked(self, _btn):
        self.update_bar.set_visible(False)
        if self._available_update_ver:
            self.settings.set("dismissed_update_version", self._available_update_ver)
        active = self._get_active_container()
        if active is not None:
            active.grab_active_focus()

    def open_theme_studio(self):
        if self._studio_dialog is not None:
            self._studio_dialog.present()
            return
        self._studio_dialog = ThemeStudioDialog(self, self.settings)
        self._studio_dialog.connect("close-request", self._on_studio_closed)
        self._studio_dialog.present()

    def _on_studio_closed(self, _dialog):
        self._studio_dialog = None
        GLib.idle_add(lambda: (trim_memory(), False)[1])
        return False

    def _sync_snow_overlay(self):
        enabled = is_snow_active(
            self.settings.get("snow_mode", DEFAULT_SETTINGS["snow_mode"])
        )
        falling = bool(self.settings.get("snow_fall", DEFAULT_SETTINGS["snow_fall"]))
        self.snow_drift.set_snow_state(enabled, falling)

    def _on_window_active_changed(self, _window, _pspec):
        if self._is_closed:
            return
        active = self.is_active()
        self.snow_drift.set_window_active(active)
        if active and self.settings.get("blur_mode", "off") == "static":
            self._refresh_static_blur_layer(force=False)

    def _refresh_static_blur_layer(self, force=False):
        if self._is_closed or self._wallpaper_loading:
            return
        now = time.monotonic()
        if not force and (now - self._last_wallpaper_check) < 1.5:
            return

        self._wallpaper_loading = True
        self._last_wallpaper_check = now

        def _worker():
            wp_path = detect_wallpaper_path()
            sig = None
            if wp_path:
                try:
                    sig = (wp_path, os.stat(wp_path).st_mtime_ns)
                except OSError:
                    wp_path = None
                    sig = None
            GLib.idle_add(self._apply_detected_wallpaper, wp_path, sig)

        import threading
        threading.Thread(target=_worker, daemon=True).start()

    def _apply_detected_wallpaper(self, wp_path, sig):
        self._wallpaper_loading = False
        if self._is_closed:
            return False
        if self._wallpaper_initialized and sig == self._current_wallpaper_sig:
            return False

        self._wallpaper_initialized = True
        self._current_wallpaper_sig = sig

        if self._wallpaper_pic is not None:
            self.static_bg_container.remove(self._wallpaper_pic)
            self._wallpaper_pic = None

        if wp_path:
            self.static_bg_container.remove_css_class("tuxixi-static-blur-fallback")
            try:
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf

                tiny = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    wp_path, 160, 90, True
                )
                w, h = tiny.get_width(), tiny.get_height()
                tiny.saturate_and_pixelate(tiny, 1.10, False)
                dark = GdkPixbuf.Pixbuf.new(
                    GdkPixbuf.Colorspace.RGB, False, 8, w, h
                )
                dark.fill(0x080B10FF)
                tiny.composite(
                    dark, 0, 0, w, h, 0, 0, 1.0, 1.0,
                    GdkPixbuf.InterpType.NEAREST, 158,
                )
                blurred = dark.scale_simple(
                    max(1, w * 4), max(1, h * 4), GdkPixbuf.InterpType.BILINEAR
                )
                texture = Gdk.Texture.new_for_pixbuf(blurred)
                pic = Gtk.Picture.new_for_paintable(texture)
                del tiny, dark, blurred, texture
            except Exception:
                pic = Gtk.Picture.new_for_filename(wp_path)

            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            pic.set_hexpand(True)
            pic.set_vexpand(True)
            self.static_bg_container.append(pic)
            self._wallpaper_pic = pic
        else:
            self.static_bg_container.add_css_class("tuxixi-static-blur-fallback")

        return False

    def _on_tabbar_scroll(self, _controller, dx, dy):
        hadj = self.tabs_scroller.get_hadjustment()
        if not hadj:
            return False
        delta = dx if abs(dx) > abs(dy) else dy
        step = 45.0
        new_val = max(
            hadj.get_lower(),
            min(hadj.get_upper() - hadj.get_page_size(), hadj.get_value() + delta * step),
        )
        hadj.set_value(new_val)
        return True

    def _scroll_to_tab_item(self, tab_item):
        def _do_scroll():
            hadj = self.tabs_scroller.get_hadjustment()
            if not hadj:
                return False
            ok, bounds = tab_item.compute_bounds(self.tabs_box)
            if not ok:
                return False
            item_start = bounds.origin.x
            item_end = item_start + bounds.size.width
            view_start = hadj.get_value()
            view_end = view_start + hadj.get_page_size()

            if item_start < view_start:
                hadj.set_value(max(hadj.get_lower(), item_start - 4))
            elif item_end > view_end:
                hadj.set_value(
                    max(
                        hadj.get_lower(),
                        min(
                            hadj.get_upper() - hadj.get_page_size(),
                            item_end - hadj.get_page_size() + 4,
                        ),
                    )
                )
            return False

        GLib.idle_add(_do_scroll)

    def _get_running_processes(self, panes):
        names = []
        for pane in panes:
            name = pane.get_running_process_name()
            if name and name not in names:
                names.append(name)
        return names

    def _confirm_close_if_running(self, panes, subject, on_confirm):
        running = self._get_running_processes(panes)
        if not running:
            on_confirm()
            return

        if self._confirm_dialog is not None:
            self._confirm_dialog.present()
            return

        dialog = Gtk.Window(
            title=f"Close {subject}?",
            transient_for=self,
            modal=True,
            resizable=False,
            default_width=360,
        )
        dialog.add_css_class("tuxixi-studio")
        self._confirm_dialog = dialog

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.set_margin_top(16)
        box.set_margin_bottom(16)

        title_lbl = Gtk.Label(label=f"Close {subject}?", xalign=0)
        title_lbl.add_css_class("tuxixi-row-title")
        box.append(title_lbl)

        if len(running) == 1:
            msg = f"A process ({running[0]}) is still running.\nClosing will terminate it."
        else:
            joined = ", ".join(running[:3])
            if len(running) > 3:
                joined += f" +{len(running) - 3}"
            msg = f"Processes ({joined}) are still running.\nClosing will terminate them."

        msg_lbl = Gtk.Label(label=msg, xalign=0)
        msg_lbl.add_css_class("tuxixi-setting-sub")
        msg_lbl.set_wrap(True)
        box.append(msg_lbl)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.END)
        btn_row.set_margin_top(4)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.add_css_class("tuxixi-pill-btn")

        close_btn = Gtk.Button(label="Close")
        close_btn.add_css_class("tuxixi-studio-delete")

        def _dismiss():
            if self._confirm_dialog is dialog:
                self._confirm_dialog = None
            dialog.destroy()

        def _on_cancel(_b=None):
            _dismiss()
            active = self._get_active_container()
            if active is not None:
                active.grab_active_focus()

        def _on_confirm(_b=None):
            _dismiss()
            on_confirm()

        cancel_btn.connect("clicked", _on_cancel)
        close_btn.connect("clicked", _on_confirm)

        key_ctrl = Gtk.EventControllerKey()

        def _on_dialog_key(_ctrl, keyval, _keycode, _state):
            if keyval == Gdk.KEY_Escape:
                _on_cancel()
                return True
            return False

        key_ctrl.connect("key-pressed", _on_dialog_key)
        dialog.add_controller(key_ctrl)

        def _on_dialog_close(_win):
            if self._confirm_dialog is dialog:
                self._confirm_dialog = None
            return False

        dialog.connect("close-request", _on_dialog_close)

        btn_row.append(cancel_btn)
        btn_row.append(close_btn)
        box.append(btn_row)
        dialog.set_child(box)
        dialog.present()
        cancel_btn.grab_focus()

    def _on_close_request(self, _window):
        if not self._force_closing and not self._is_closed:
            all_panes = []
            for entry in self._tabs:
                all_panes.extend(entry["container"].panes)
            if self._get_running_processes(all_panes):
                def _do_close():
                    self._force_closing = True
                    self.close()

                self._confirm_close_if_running(all_panes, "Window", _do_close)
                return True

        if not self._is_closed and not self.is_maximized() and not self.is_fullscreen():
            w = self.get_width()
            h = self.get_height()
            if w >= 360 and h >= 240:
                self.settings.set("window_width", w)
                self.settings.set("window_height", h)
        self._is_closed = True
        self.snow_drift.cleanup()
        if self._update_check_timer_id is not None:
            GLib.source_remove(self._update_check_timer_id)
            self._update_check_timer_id = None
        if self._confirm_dialog is not None:
            dlg = self._confirm_dialog
            self._confirm_dialog = None
            dlg.destroy()
        if self._title_debounce_id is not None:
            GLib.source_remove(self._title_debounce_id)
            self._title_debounce_id = None
        if self._studio_dialog is not None:
            dialog = self._studio_dialog
            self._studio_dialog = None
            dialog.close()
        if self._wallpaper_pic is not None:
            self.static_bg_container.remove(self._wallpaper_pic)
            self._wallpaper_pic = None
        for entry in list(self._tabs):
            entry["item"].detach()
            entry["container"].cleanup()
        if self._settings_handler_id is not None:
            if self.settings.handler_is_connected(self._settings_handler_id):
                self.settings.disconnect(self._settings_handler_id)
            self._settings_handler_id = None
        return False

    def _on_settings_changed(self, _settings, key, _value):
        if key in ("blur_mode", "transparent"):
            self._apply_blur_state()
        elif key == "tab_style":
            self._update_tabs_visibility()
        elif key in ("snow_mode", "snow_fall"):
            self._sync_snow_overlay()
        elif key == "check_updates":
            if not self.settings.get("check_updates", True):
                self.update_bar.set_visible(False)

    def _apply_blur_state(self):
        blur_mode = self.settings.get("blur_mode", "off")
        self.static_bg_container.set_visible(blur_mode == "static")

        if blur_mode == "static":
            self._refresh_static_blur_layer(force=True)
            self.blur_badge.set_text("◆ Blur: Static")
            self.blur_badge.set_visible(True)
        else:
            if self._wallpaper_pic is not None:
                self.static_bg_container.remove(self._wallpaper_pic)
                self._wallpaper_pic = None
                self._wallpaper_initialized = False
                self._current_wallpaper_sig = None
                GLib.idle_add(lambda: (trim_memory(), False)[1])

            if blur_mode == "smoky":
                self.blur_badge.set_text("◆ Blur: Smoky")
                self.blur_badge.set_visible(True)
            else:
                self.blur_badge.set_visible(False)

    def _get_active_container(self):
        return self.stack.get_visible_child()

    def _get_active_terminal(self):
        container = self._get_active_container()
        if container is not None:
            return container.active_pane
        return None

    def _find_container_for_terminal(self, terminal_view):
        for entry in self._tabs:
            container = entry["container"]
            if terminal_view in container.panes:
                return container
        return None

    def _refresh_tab_titles(self):
        active_container = self._get_active_container()
        for idx, entry in enumerate(self._tabs, start=1):
            container = entry["container"]
            term = container.active_pane
            if term is None:
                continue
            dyn_title = term.get_dynamic_title()
            full_raw = term.vte.get_window_title() or term.get_current_cwd() or dyn_title
            base_title = f"{idx}: {dyn_title}" if dyn_title else f"Terminal {idx}"
            if container.pane_count > 1:
                display_title = f"{base_title} [{container.pane_count}]"
            else:
                display_title = base_title
            entry["item"].set_title(display_title, tooltip=full_raw)
            if container is active_container:
                win_title = f"TUXIXI — {dyn_title}" if dyn_title else "TUXIXI"
                if win_title != self._last_win_title:
                    self._last_win_title = win_title
                    self.set_title(win_title)

    def _on_add_tab_clicked(self, _btn):
        active = self._get_active_terminal()
        cwd = active.get_current_cwd() if active else None
        self.add_tab(cwd=cwd)

    def _on_split_btn_clicked(self, _btn):
        container = self._get_active_container()
        if container is not None:
            container.split_pane(direction="horizontal")

    def _on_split_btn_right_clicked(self, gesture, _n_press, _x, _y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        container = self._get_active_container()
        if container is not None:
            container.split_pane(direction="vertical")

    def _wire_terminal_signals(self, _container, terminal_view):
        terminal_view.connect("request-new-window", self._on_request_new_window)
        terminal_view.connect("request-new-tab", self._on_request_new_tab)
        terminal_view.connect("request-close-tab", self._on_request_close_tab)
        terminal_view.connect("request-split", self._on_request_split)
        terminal_view.connect("request-focus-pane", self._on_request_focus_pane)
        terminal_view.connect("request-resize-pane", self._on_request_resize_pane)
        terminal_view.connect("pane-focused", self._on_pane_focused)
        terminal_view.connect("request-switch-tab", self._on_request_switch_tab)
        terminal_view.connect("request-select-tab-index", self._on_request_select_tab_index)
        terminal_view.connect("request-theme-studio", self._on_request_theme_studio)
        terminal_view.connect("title-changed", self._on_terminal_title_changed)
        terminal_view.connect("session-closed", self._on_session_closed)

    def _update_tabs_visibility(self):
        tab_style = self.settings.get("tab_style", DEFAULT_SETTINGS["tab_style"])
        is_classic = tab_style == "classic"
        if is_classic:
            self.tabbar.add_css_class("tuxixi-tabbar-classic")
            self.tabbar.remove_css_class("tuxixi-tabbar-single")
            self.tabs_box.set_homogeneous(False)
            self.tabs_box.set_spacing(4)
            self.tabs_box.set_visible(True)
        else:
            self.tabbar.remove_css_class("tuxixi-tabbar-classic")
            self.tabs_box.set_homogeneous(True)
            self.tabs_box.set_spacing(0)
            show_tabs = len(self._tabs) > 1
            self.tabs_box.set_visible(show_tabs)
            if show_tabs:
                self.tabbar.remove_css_class("tuxixi-tabbar-single")
            else:
                self.tabbar.add_css_class("tuxixi-tabbar-single")

        last_idx = len(self._tabs) - 1
        for i, entry in enumerate(self._tabs):
            item = entry["item"]
            item.set_tab_style(tab_style)
            if i == last_idx:
                item.add_css_class("tuxixi-tab-last")
            else:
                item.remove_css_class("tuxixi-tab-last")

    def add_tab(self, cwd=None, command_argv=None):
        self._uid_seq += 1
        page_name = f"tab-{self._uid_seq}"
        tab_number = len(self._tabs) + 1

        pane_container = TuxixiPaneContainer(
            settings_manager=self.settings,
            initial_cwd=cwd,
            command_argv=command_argv,
            on_terminal_created=self._wire_terminal_signals,
            on_state_changed=lambda _c: self._refresh_tab_titles(),
            on_empty=self.close_tab,
        )

        tab_item = TuxixiTabItem(
            title=f"{tab_number}: ~",
            on_select=lambda c=pane_container: self.select_tab(c),
            on_close=lambda c=pane_container: self.request_close_tab(c),
        )

        self._tabs.append({
            "container": pane_container,
            "item": tab_item,
            "name": page_name,
        })

        self.tabs_box.append(tab_item)
        self.stack.add_named(pane_container, page_name)
        self._update_tabs_visibility()
        self._refresh_tab_titles()
        self.select_tab(pane_container)

    def select_tab(self, pane_container):
        target_item = None
        for entry in self._tabs:
            is_target = entry["container"] is pane_container
            entry["item"].set_active(is_target)
            if is_target:
                target_item = entry["item"]

        if target_item is not None:
            self.stack.set_visible_child(pane_container)
            pane_container.grab_active_focus()
            self._refresh_tab_titles()
            self._scroll_to_tab_item(target_item)

    def select_tab_by_index(self, index):
        if 0 <= index < len(self._tabs):
            self.select_tab(self._tabs[index]["container"])

    def switch_tab_relative(self, delta):
        if len(self._tabs) <= 1:
            return
        active_container = self._get_active_container()
        current_idx = next(
            (i for i, entry in enumerate(self._tabs) if entry["container"] is active_container),
            0,
        )
        next_idx = (current_idx + delta) % len(self._tabs)
        self.select_tab(self._tabs[next_idx]["container"])

    def close_tab(self, pane_container):
        index = next(
            (i for i, entry in enumerate(self._tabs) if entry["container"] is pane_container),
            None,
        )
        if index is None:
            return

        was_active = self.stack.get_visible_child() is pane_container
        entry = self._tabs.pop(index)

        entry["item"].detach()
        entry["container"].cleanup()
        self.tabs_box.remove(entry["item"])
        self.stack.remove(entry["container"])

        if not self._tabs:
            self.close()
            return

        self._update_tabs_visibility()
        self._refresh_tab_titles()

        if was_active:
            next_index = min(index, len(self._tabs) - 1)
            self.select_tab(self._tabs[next_index]["container"])

        GLib.idle_add(lambda: (trim_memory(), False)[1])

    def _on_request_new_tab(self, terminal_view):
        self.add_tab(cwd=terminal_view.get_current_cwd())

    def request_close_tab(self, pane_container):
        self._confirm_close_if_running(
            pane_container.panes,
            "Tab",
            lambda: self.close_tab(pane_container),
        )

    def _on_request_close_tab(self, terminal_view):
        container = self._find_container_for_terminal(terminal_view)
        if container is not None:
            subject = "Pane" if container.pane_count > 1 else "Tab"
            self._confirm_close_if_running(
                [terminal_view],
                subject,
                lambda: container.close_pane(terminal_view),
            )

    def _on_request_split(self, terminal_view, direction):
        container = self._find_container_for_terminal(terminal_view)
        if container is not None:
            container.split_pane(target_pane=terminal_view, direction=direction)

    def _on_request_focus_pane(self, terminal_view, direction):
        container = self._find_container_for_terminal(terminal_view)
        if container is not None:
            container.focus_direction(direction)

    def _on_request_resize_pane(self, terminal_view, direction):
        container = self._find_container_for_terminal(terminal_view)
        if container is not None:
            container.resize_direction(direction)

    def _on_pane_focused(self, terminal_view):
        container = self._find_container_for_terminal(terminal_view)
        if container is not None and container.active_pane is not terminal_view:
            container.set_active_pane(terminal_view, grab_focus=False)

    def _on_request_theme_studio(self, _terminal_view):
        self.open_theme_studio()

    def _schedule_refresh_tab_titles(self):
        if self._is_closed or self._title_debounce_id is not None:
            return
        self._title_debounce_id = GLib.timeout_add(80, self._on_title_debounce_fire)

    def _on_title_debounce_fire(self):
        self._title_debounce_id = None
        if not self._is_closed:
            self._refresh_tab_titles()
        return False

    def _on_terminal_title_changed(self, _terminal_view, _title):
        self._schedule_refresh_tab_titles()

    def _on_session_closed(self, terminal_view, _status):
        container = self._find_container_for_terminal(terminal_view)
        if container is not None:
            container.close_pane(terminal_view)

    def _on_request_switch_tab(self, _terminal_view, delta):
        self.switch_tab_relative(delta)

    def _on_request_select_tab_index(self, _terminal_view, index):
        self.select_tab_by_index(index)

    def _on_request_new_window(self, _terminal_view, cwd):
        self.app.open_new_window(cwd=cwd)
