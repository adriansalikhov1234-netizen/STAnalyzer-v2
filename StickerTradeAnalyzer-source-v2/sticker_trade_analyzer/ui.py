from __future__ import annotations

import logging
import queue
import random
import threading
import time
import tkinter as tk
from collections import Counter
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import numpy as np
from PIL import Image, ImageTk, ImageDraw

from .history import HistoryManager
from .hotkeys import GlobalHotkeys
from .models import Rect, Sticker, TradeAnalysis
from .overlay import ScreenOverlay
from .detector import ScreenDetector, unknown_items
from .recognition import StickerMatcher
from .screen_capture import capture, roblox_windows, virtual_desktop
from .settings import Settings, user_data_dir
from .sticker_database import StickerDatabase
from .trade_analyzer import analyze_trade
from .models import Recognition
from .verdict import badge_spot, judge, unexplained
from .trade_window import TradeWindow, crop, yellow_share

log = logging.getLogger(__name__)

BG = "#17472f"
PANEL = "#f1e4c7"
PANEL_DARK = "#30251b"
BRASS = "#d5ad65"
TEXT = "#352719"
MUTED = "#80694b"
GREEN = "#397a46"
RED = "#a7463a"
BUTTON = "#765032"
BG_TEXT = "#ecdfc2"
BG_MUTED = "#c7b58f"
THEME_LABELS = {"Game Center": "Фетр и кожа", "Notebook": "Линованный блокнот"}
THEME_KEYS = {label: key for key, label in THEME_LABELS.items()}


def _set_palette(theme: str) -> None:
    global BG, PANEL, PANEL_DARK, BRASS, TEXT, MUTED, GREEN, RED, BUTTON, BG_TEXT, BG_MUTED
    if theme == "Notebook":
        BG, PANEL, PANEL_DARK = "#f2e4ac", "#fff5d7", "#30251b"
        BRASS, TEXT, MUTED = "#9b5a2b", "#3c291b", "#806448"
        GREEN, RED, BUTTON = "#397a46", "#a7463a", "#80502f"
        BG_TEXT, BG_MUTED = TEXT, MUTED
    else:
        BG, PANEL, PANEL_DARK = "#17472f", "#f1e4c7", "#30251b"
        BRASS, TEXT, MUTED = "#95632e", "#352719", "#70583d"
        GREEN, RED, BUTTON = "#397a46", "#a7463a", "#765032"
        BG_TEXT, BG_MUTED = "#ecdfc2", "#c7b58f"


def _texture(width: int, height: int, theme: str) -> Image.Image:
    """Make a quiet felt or ruled-paper texture without external image assets."""
    noise = Image.effect_noise((width, height), 24).convert("L")
    if theme == "Notebook":
        base = (245, 230, 174)
        channels = [Image.eval(noise, lambda v, b=b: max(0, min(255, b + round((v - 128) * 0.12))))
                    for b in base]
        paper = Image.merge("RGB", channels)
        draw = ImageDraw.Draw(paper)
        for y in range(24, height, 34):
            draw.line((0, y, width, y), fill="#d9cf9a", width=1)
        draw.line((54, 0, 54, height), fill="#ce9675", width=2)
        draw.line((58, 0, 58, height), fill="#e7b99b", width=1)
        return paper

    base = (22, 73, 47)
    channels = [Image.eval(noise, lambda v, b=b: max(0, min(255, b + round((v - 128) * 0.10))))
                for b in base]
    felt = Image.merge("RGB", channels)
    draw = ImageDraw.Draw(felt)
    rng = random.Random(47)
    for _ in range(max(100, width * height // 900)):
        x, y = rng.randrange(width), rng.randrange(height)
        length = rng.randrange(2, 8)
        shade = rng.choice(("#194a31", "#204e36", "#16452d", "#1b4932"))
        draw.line((x, y, min(width - 1, x + length), y), fill=shade, width=1)
    return felt


def _leather_texture(width: int = 360, height: int = 78) -> Image.Image:
    noise = Image.effect_noise((width, height), 31).convert("L")
    base = (104, 57, 33)
    channels = [Image.eval(noise, lambda v, b=b: max(0, min(255, b + round((v - 128) * 0.25))))
                for b in base]
    leather = Image.merge("RGB", channels)
    draw = ImageDraw.Draw(leather)
    rng = random.Random(83)
    for _ in range(240):
        y = rng.randrange(height)
        x = rng.randrange(width)
        length = rng.randrange(8, 65)
        color = rng.choice(("#6a3c25", "#70412a", "#78462b", "#824c2e"))
        draw.line((x, y, min(width - 1, x + length), y + rng.choice((-1, 0, 1))), fill=color, width=1)
    draw.line((0, 1, width, 1), fill="#b77b4a", width=1)
    return leather


class TactileButton(tk.Canvas):
    """Small custom-drawn beveled control in place of the flat system button."""

    def __init__(self, parent: tk.Misc, text: str, command, *, small: bool,
                 color: str | None = None) -> None:
        self.text = text
        self.command = command
        self.base = color or BUTTON
        self.small = small
        self.selected = False
        self.hovered = False
        self.pressed = False
        font = ("Segoe UI", 9 if small else 10, "bold")
        from tkinter import font as tkfont
        measure = tkfont.Font(root=parent.winfo_toplevel(), family=font[0], size=font[1], weight="bold")
        self.width = measure.measure(text) + (26 if small else 34)
        self.height = 33 if small else 40
        try:
            bg = parent.cget("bg")
        except tk.TclError:
            bg = BG
        super().__init__(parent, width=self.width, height=self.height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.font_spec = font
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self._draw()

    @staticmethod
    def _shade(color: str, amount: float) -> str:
        values = tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))
        shifted = tuple(max(0, min(255, int(v + (255 - v) * amount if amount >= 0 else v * (1 + amount))))
                        for v in values)
        return "#%02x%02x%02x" % shifted

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.width, self.height
        face = "#b1843f" if self.selected else self.base
        if self.hovered and not self.selected:
            face = self._shade(face, 0.10)
        dy = 1 if self.pressed else 0
        self.create_rectangle(3, 5, w - 2, h - 1, fill="#28190f", outline="#28190f")
        self.create_rectangle(1, 1 + dy, w - 4, h - 5 + dy, fill="#3f2817", outline="#d4ae68", width=2)
        top, bottom = 3 + dy, h - 7 + dy
        inner = self._shade(face, 0.24)
        lower = self._shade(face, -0.22)
        count = max(1, bottom - top)
        for y in range(top, bottom):
            portion = (y - top) / count
            color = self._shade(inner, -0.40 * portion)
            self.create_line(4, y, w - 7, y, fill=color)
        self.create_rectangle(4, top, w - 7, bottom, outline=self._shade(face, 0.30), width=1)
        self.create_line(6, top + 1, w - 9, top + 1, fill=self._shade(face, 0.42), width=1)
        self.create_line(6, bottom - 1, w - 9, bottom - 1, fill=self._shade(lower, -0.15), width=2)
        ty = h // 2 + dy - 1
        self.create_text(w // 2 + 1, ty + 1, text=self.text, fill="#3a2618", font=self.font_spec)
        self.create_text(w // 2, ty, text=self.text, fill="#fff0d2", font=self.font_spec)

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self._draw()

    def _enter(self, _event) -> None:
        self.hovered = True
        self._draw()

    def _leave(self, _event) -> None:
        self.hovered = False
        self.pressed = False
        self._draw()

    def _press(self, _event) -> None:
        self.pressed = True
        self._draw()

    def _release(self, event) -> None:
        was_pressed = self.pressed
        self.pressed = False
        self._draw()
        if was_pressed and 0 <= event.x <= self.width and 0 <= event.y <= self.height:
            self.command()


class AnalyzerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Sticker Trade Analyzer")
        self.root.geometry("900x620")
        self.root.minsize(820, 580)
        self.data = user_data_dir()
        self._configure_logging()
        self.settings = Settings.load()
        self.root.geometry("900x620" if self.settings.compact_mode else "980x680")
        _set_palette(self.settings.theme)
        self.surface_photo = ImageTk.PhotoImage(_texture(1280, 880, self.settings.theme))
        self.leather_photo = ImageTk.PhotoImage(_leather_texture())
        self.root.configure(bg=BG)
        self.database = StickerDatabase()
        self.history = HistoryManager()
        self.matcher = StickerMatcher(self.database.items)
        self.trade_window: TradeWindow | None = None
        self.vision_lock = threading.Lock()
        self.annotation_overlay: ScreenOverlay | None = None
        self.detected_window: Rect | None = None
        self.marks: list | None = None
        self.highlight_thread: threading.Thread | None = None
        self.detector: ScreenDetector | None = None
        self.detector_source = None
        self.root.after(200, self._draw_marks)
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._refresh_in_progress = False
        self.state = "Stopped"
        self.scan_thread: threading.Thread | None = None
        self.scan_stop = threading.Event()
        self.offer: dict[str, dict[str, int]] = {"A": {}, "B": {}}
        self.locks: dict[str, dict[str, int]] = {"A": {}, "B": {}}
        self.last_history_key: str | None = None
        self.preview_photo: ImageTk.PhotoImage | None = None
        self.database_photo: ImageTk.PhotoImage | None = None
        self.current_page = "Главная"
        self._style()
        self.hotkeys = GlobalHotkeys(self.settings.hotkeys or {}, self.events)
        self.hotkeys.start()
        self.root.attributes("-topmost", self.settings.always_on_top)
        self._build_shell()
        self.show_page("Главная")
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(120, self._poll_events)
        if self.settings.auto_update_prices and self._cache_is_stale():
            self.refresh_prices(silent=True)

    def _configure_logging(self) -> None:
        try:
            log_dir = user_data_dir() / "logs"
            log_dir.mkdir(exist_ok=True)
            logging.basicConfig(filename=log_dir / "app.log", level=logging.INFO,
                                format="%(asctime)s %(levelname)s %(name)s %(message)s")
        except OSError:
            logging.basicConfig(level=logging.INFO)

    def _style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TCombobox", fieldbackground="#fff7df", background="#cfaa61",
                        foreground="#382719", arrowcolor="#382719")
        style.map("TCombobox", fieldbackground=[("readonly", "#fff7df")],
                  foreground=[("readonly", "#382719")])
        style.configure("Treeview", background="#fff5d9", foreground="#382719",
                        fieldbackground="#fff5d9", rowheight=27, borderwidth=1,
                        relief="sunken", font=("Segoe UI", 9))
        style.map("Treeview", background=[("selected", "#bc9448")],
                  foreground=[("selected", "#fff7df")])
        style.configure("Treeview.Heading", background="#80502f", foreground="#fff0d2",
                        relief="raised", borderwidth=2, font=("Segoe UI", 9, "bold"))

    def _build_shell(self) -> None:
        header = tk.Canvas(self.root, height=82, bg="#70412a", highlightthickness=0, bd=0)
        header.pack(fill="x", padx=10, pady=(10, 6))
        self.header_canvas = header
        self.state_label = tk.Label(header, text="● STOPPED", bg="#4c2b1b", fg="#e6cf9c",
                                    font=("Segoe UI", 10, "bold"), padx=16, pady=9,
                                    relief=tk.RAISED, bd=3, highlightthickness=1,
                                    highlightbackground="#bd8c54")
        self.header_status_window = header.create_window(0, 40, window=self.state_label, anchor="e")
        header.bind("<Configure>", self._paint_header)
        nav = self._surface_frame(self.root)
        nav.pack(fill="x", padx=12, pady=(0, 8))
        self.nav_buttons: dict[str, TactileButton] = {}
        for name in ("Главная", "Настройки", "База стикеров", "История", "О программе"):
            button = self._button(nav, name, lambda page=name: self.show_page(page), small=True)
            button.pack(side="left", padx=(0, 8), pady=2)
            self.nav_buttons[name] = button
        self.page = self._surface_frame(self.root)
        self.page_wallpaper = self.page.winfo_children()[0]
        self.page.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        footer = tk.Canvas(self.root, height=30, bg="#4c2b1b", highlightthickness=0, bd=0)
        footer.pack(fill="x", side="bottom")
        self.footer_label = tk.Label(footer, text=self._price_status(), bg="#4c2b1b", fg="#ead6b0",
                                     font=("Segoe UI", 8), anchor="w")
        footer.create_window(10, 15, window=self.footer_label, anchor="w")
        footer.create_text(footer.winfo_reqwidth() - 10, 15,
                           text="F1 запуск  •  F2 пауза  •  F3 стоп", fill="#e5c16e",
                           font=("Segoe UI", 8), anchor="e", tags="hotkeys")
        footer.bind("<Configure>", lambda event: footer.coords("hotkeys", event.width - 10, 15))
        self.footer_canvas = footer
        self._paint_header()

    def _paint_header(self, _event=None) -> None:
        if not hasattr(self, "header_canvas"):
            return
        canvas = self.header_canvas
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        canvas.delete("leather")
        tile_width = self.leather_photo.width()
        for x in range(0, width, tile_width):
            canvas.create_image(x, 0, image=self.leather_photo, anchor="nw", tags="leather")
        canvas.create_line(0, 3, width, 3, fill="#b77b4a", width=1, tags="leather")
        canvas.create_line(0, height - 8, width, height - 8, fill="#3a2116", width=3, tags="leather")
        canvas.create_line(0, height - 11, width, height - 11, fill="#d8b681", width=1, tags="leather")
        for x in range(10, width, 14):
            canvas.create_line(x, height - 9, x + 5, height - 9, fill="#ead4ac", width=1, tags="leather")
        canvas.delete("brand")
        canvas.create_oval(21, 15, 72, 66, fill="#3a2518", outline="#3a2518", width=2, tags="brand")
        canvas.create_oval(18, 12, 69, 63, fill="#c89b4b", outline="#f1d99d", width=3, tags="brand")
        canvas.create_oval(24, 18, 63, 57, outline="#93632d", width=2, tags="brand")
        canvas.create_text(43, 38, text="ST", fill="#4b2d19", font=("Georgia", 14, "bold"), tags="brand")
        canvas.create_text(86, 29, text="STICKER TRADE ANALYZER", fill="#fff3d7",
                           font=("Segoe UI", 16, "bold"), anchor="w", tags="brand")
        canvas.create_text(87, 52, text="Bee Swarm Simulator   •   value bands in Star Signs",
                           fill="#e6c27c", font=("Segoe UI", 9), anchor="w", tags="brand")
        canvas.coords(self.header_status_window, width - 17, max(22, (height - 9) // 2))

    def _surface_frame(self, parent: tk.Misc, **kwargs) -> tk.Frame:
        frame = tk.Frame(parent, bg=BG, **kwargs)
        wallpaper = tk.Label(frame, image=self.surface_photo, bd=0, highlightthickness=0, anchor="nw")
        wallpaper.place(x=0, y=0, relwidth=1, relheight=1)
        wallpaper.lower()
        return frame

    def _button(self, parent: tk.Misc, text: str, command, small: bool = False,
                color: str | None = None) -> TactileButton:
        return TactileButton(parent, text, command, small=small, color=color)

    def _panel(self, parent: tk.Misc, title: str, **kwargs) -> tk.LabelFrame:
        panel = tk.LabelFrame(parent, text=title, bg=PANEL, fg=BRASS,
                              font=("Georgia", 10, "bold"), bd=4, relief=tk.RIDGE,
                              padx=9, pady=8, labelanchor="nw", **kwargs)
        return panel

    def show_page(self, page: str) -> None:
        self.current_page = page
        for child in self.page.winfo_children():
            if child is not self.page_wallpaper:
                child.destroy()
        for name, button in self.nav_buttons.items():
            button.set_selected(name == page)
        if page == "Главная":
            self._build_home()
        elif page == "Настройки":
            self._build_settings()
        elif page == "База стикеров":
            self._build_database()
        elif page == "История":
            self._build_history()
        else:
            self._build_about()

    def _build_home(self) -> None:
        top = self._surface_frame(self.page)
        top.pack(fill="x", pady=(0, 8))
        self._button(top, "▶  Запуск", self.start_recognition, color="#527a43").pack(side="left", padx=(0, 6))
        self._button(top, "Ⅱ  Пауза / продолжить", self.toggle_pause, color="#a57930").pack(side="left", padx=6)
        self._button(top, "■  Стоп", self.stop_recognition, color="#914b36").pack(side="left", padx=6)
        self._button(top, "↻  Обновить цены", self.refresh_prices, small=True).pack(side="right", padx=4)
        self._button(top, "Найти Roblox", self.detect_roblox, small=True).pack(side="right", padx=4)

        columns = self._surface_frame(self.page)
        columns.pack(fill="both", expand=True)
        left = self._surface_frame(columns, width=350)
        left.pack(side="left", fill="both", padx=(0, 8))
        left.pack_propagate(False)
        right = self._surface_frame(columns)
        right.pack(side="left", fill="both", expand=True)

        capture_panel = self._panel(left, "ЗАХВАТ И РАСПОЗНАВАНИЕ")
        capture_panel.pack(fill="x", pady=(0, 8))
        row = tk.Frame(capture_panel, bg=PANEL)
        row.pack(fill="x", pady=(0, 7))
        self._button(row, "Сканировать экран", self.scan_once, small=True).pack(side="left")
        self.roi_label = tk.Label(capture_panel, text="Трейд будет найден автоматически по тексту и элементам окна Roblox.", bg=PANEL,
                                  fg=MUTED, anchor="w", justify="left", font=("Segoe UI", 8))
        self.roi_label.pack(fill="x", pady=(0, 5))
        self.preview = tk.Label(capture_panel, text="Ожидание окна обмена Roblox",
                                bg=PANEL_DARK, fg="#dfcfac", height=11, relief=tk.SUNKEN, bd=3)
        self.preview.pack(fill="x")
        self.templates_label = tk.Label(capture_panel, text=self._template_status(), bg=PANEL,
                                        fg=MUTED, anchor="w", font=("Segoe UI", 8))
        self.templates_label.pack(fill="x", pady=(6, 0))
        check_panel = self._panel(left, "ПЕРЕД ОБМЕНОМ")
        check_panel.pack(fill="x")
        tk.Label(check_panel,
                 text="1. Откройте окно обмена в Roblox.\n"
                      "2. Приложение найдёт подписи предложений на всём экране.\n"
                      "3. Исправьте неизвестные предметы и количество вручную.\n\n"
                      "W/F/L сравнивает ценовые диапазоны. Demand показан отдельно; "
                      "он не меняет опубликованные цены.",
                 bg=PANEL, fg=TEXT, anchor="w", justify="left", wraplength=410,
                 font=("Segoe UI", 9), padx=5, pady=4).pack(fill="x")

        self.side_widgets: dict[str, dict[str, Any]] = {}
        sides = self._surface_frame(right)
        sides.pack(fill="both", expand=True)
        for side, label in (("A", "СТОРОНА A  •  ВЫ ОТДАЁТЕ"), ("B", "СТОРОНА B  •  ВЫ ПОЛУЧАЕТЕ")):
            panel = self._panel(sides, label)
            panel.pack(fill="both", expand=True, pady=(0, 8))
            list_area = tk.Frame(panel, bg=PANEL)
            list_area.pack(fill="both", expand=True, pady=(0, 5))
            listbox = tk.Listbox(list_area, bg="#fff7df", fg="#392819", height=5,
                                 relief=tk.SUNKEN, bd=3, selectbackground="#b88737",
                                 selectforeground="#fff6dc",
                                 font=("Segoe UI", 9), activestyle="none")
            list_scroll = tk.Scrollbar(list_area, command=listbox.yview, relief=tk.SUNKEN, bd=2)
            listbox.configure(yscrollcommand=list_scroll.set)
            listbox.pack(side="left", fill="both", expand=True)
            list_scroll.pack(side="right", fill="y")
            listbox.bind("<MouseWheel>", lambda event, lb=listbox: lb.yview_scroll(-int(event.delta / 120), "units"))
            controls = tk.Frame(panel, bg=PANEL)
            controls.pack(fill="x")
            names = [item.name for item in self.database.items]
            combo = ttk.Combobox(controls, values=names, width=31, state="normal")
            combo.pack(side="left", fill="x", expand=True, padx=(0, 5))
            qty = tk.Spinbox(controls, from_=1, to=999, width=4)
            qty.pack(side="left", padx=(0, 5))
            self._button(controls, "Задать", lambda s=side, c=combo, q=qty: self.set_manual_item(s, c.get(), q.get()), small=True).pack(side="left", padx=2)
            self._button(controls, "Удалить", lambda s=side, lb=listbox: self.remove_selected(s, lb), small=True).pack(side="left", padx=2)
            unknown = tk.Label(panel, text="", bg=PANEL, fg="#8c4b25", anchor="w", justify="left",
                               font=("Segoe UI", 8), wraplength=600)
            unknown.pack(fill="x", pady=(4, 0))
            self.side_widgets[side] = {"list": listbox, "combo": combo, "qty": qty, "unknown": unknown}

        result = self._panel(right, "ОЦЕНКА ТРЕЙДА")
        result.pack(fill="x")
        self.result_title = tk.Label(result, text="—  ОЖИДАНИЕ ДАННЫХ", bg=PANEL, fg=TEXT,
                                     font=("Segoe UI", 17, "bold"), anchor="w")
        self.result_title.pack(fill="x")
        self.result_values = tk.Label(result, text="A: —    B: —    B − A: —", bg=PANEL, fg=TEXT,
                                      font=("Segoe UI", 10), anchor="w", pady=3)
        self.result_values.pack(fill="x")
        self.result_detail = tk.Label(result, text="Откройте трейд в Roblox или внесите предметы вручную.",
                                      bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w", justify="left",
                                      wraplength=680)
        self.result_detail.pack(fill="x")
        self._render_offers()

    def _build_settings(self) -> None:
        panel = self._panel(self.page, "ПАРАМЕТРЫ РАСПОЗНАВАНИЯ")
        panel.pack(fill="x", anchor="n")
        self.cols_var = tk.StringVar(value=str(self.settings.grid_columns))
        self.rows_var = tk.StringVar(value=str(self.settings.grid_rows))
        self.interval_var = tk.StringVar(value=str(self.settings.scan_interval_seconds))
        self.threshold_var = tk.StringVar(value=str(self.settings.confidence_threshold))
        self.overlay_var = tk.BooleanVar(value=self.settings.show_overlay)
        self.update_var = tk.BooleanVar(value=self.settings.auto_update_prices)
        self.hours_var = tk.StringVar(value=str(self.settings.price_update_hours))
        self.top_var = tk.BooleanVar(value=self.settings.always_on_top)
        self.compact_var = tk.BooleanVar(value=self.settings.compact_mode)
        self.theme_var = tk.StringVar(value=THEME_LABELS[self.settings.theme])
        self._setting_row(panel, "Число столбцов слотов", self.cols_var, "1–8")
        self._setting_row(panel, "Число строк слотов", self.rows_var, "1–8")
        self._setting_row(panel, "Интервал распознавания (сек.)", self.interval_var, "0.25–20")
        self._setting_row(panel, "Порог уверенности", self.threshold_var, "0.50–0.99")
        self._setting_row(panel, "Обновлять цены каждые (часы)", self.hours_var, "1–168")
        theme_row = tk.Frame(panel, bg=PANEL)
        theme_row.pack(fill="x", pady=3)
        tk.Label(theme_row, text="Тема интерфейса", bg=PANEL, fg=TEXT, width=34, anchor="w").pack(side="left")
        ttk.Combobox(theme_row, textvariable=self.theme_var, values=tuple(THEME_KEYS),
                     state="readonly", width=21).pack(side="left")
        tk.Checkbutton(panel, text="Автоматически обновлять цены при запуске/устаревшем кеше",
                       variable=self.update_var, bg=PANEL, fg=TEXT, selectcolor=PANEL_DARK,
                       activebackground=PANEL, activeforeground=TEXT).pack(anchor="w", pady=3)
        tk.Checkbutton(panel, text="Закрепить окно поверх других окон", variable=self.top_var,
                       bg=PANEL, fg=TEXT, selectcolor=PANEL_DARK, activebackground=PANEL,
                       activeforeground=TEXT).pack(anchor="w", pady=3)
        tk.Checkbutton(panel, text="Компактное окно", variable=self.compact_var, bg=PANEL,
                       fg=TEXT, selectcolor=PANEL_DARK, activebackground=PANEL,
                       activeforeground=TEXT).pack(anchor="w", pady=3)
        tk.Checkbutton(panel, text="Подсвечивать найденные стикеры поверх Roblox",
                       variable=self.overlay_var, bg=PANEL, fg=TEXT, selectcolor=PANEL_DARK,
                       activebackground=PANEL, activeforeground=TEXT).pack(anchor="w", pady=3)

        hotkeys = self._panel(self.page, "ГЛОБАЛЬНЫЕ ГОРЯЧИЕ КЛАВИШИ WINDOWS")
        hotkeys.pack(fill="x", pady=10)
        self.hotkey_vars: dict[str, tk.StringVar] = {}
        options = [f"F{i}" for i in range(1, 13)]
        for action, label in (("start", "Запуск"), ("pause", "Пауза / продолжить"), ("stop", "Стоп")):
            row = tk.Frame(hotkeys, bg=PANEL)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=label, width=24, anchor="w", bg=PANEL, fg=TEXT).pack(side="left")
            var = tk.StringVar(value=(self.settings.hotkeys or {}).get(action, "F1"))
            self.hotkey_vars[action] = var
            ttk.Combobox(row, textvariable=var, values=options, state="readonly", width=8).pack(side="left")
        tk.Label(hotkeys, text="Клавиши, занятые другими приложениями, будут отмечены в строке состояния.",
                 bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(5, 0))
        self._button(self.page, "Сохранить настройки", self.save_settings).pack(anchor="w", pady=2)

    def _setting_row(self, parent: tk.Misc, label: str, variable: tk.StringVar, hint: str) -> None:
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=label, bg=PANEL, fg=TEXT, width=34, anchor="w").pack(side="left")
        tk.Entry(row, textvariable=variable, width=13, relief=tk.SUNKEN, bd=2).pack(side="left")
        tk.Label(row, text=hint, bg=PANEL, fg=MUTED, padx=8).pack(side="left")

    def _build_database(self) -> None:
        toolbar = self._surface_frame(self.page)
        toolbar.pack(fill="x", pady=(0, 7))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self._filter_database())
        tk.Label(toolbar, text="Поиск", bg=BG, fg=BG_TEXT).pack(side="left", padx=(0, 5))
        tk.Entry(toolbar, textvariable=self.search_var, width=40, relief=tk.SUNKEN, bd=2).pack(side="left")
        self._button(toolbar, "Обновить каталог", self.refresh_prices, small=True).pack(side="right")
        split = tk.PanedWindow(self.page, orient=tk.HORIZONTAL, bg=BG, sashwidth=5, relief=tk.FLAT)
        split.pack(fill="both", expand=True)
        list_frame = self._surface_frame(split)
        detail = self._panel(split, "ВЫБРАННЫЙ СТИКЕР")
        split.add(list_frame, minsize=600)
        split.add(detail, minsize=300)
        self.db_tree = ttk.Treeview(list_frame, columns=("category", "range", "demand"), show="tree headings")
        self.db_tree.heading("#0", text="Стикер")
        self.db_tree.heading("category", text="Категория")
        self.db_tree.heading("range", text="Цена, ★")
        self.db_tree.heading("demand", text="Спрос")
        self.db_tree.column("#0", width=245)
        self.db_tree.column("category", width=145)
        self.db_tree.column("range", width=100, anchor="center")
        self.db_tree.column("demand", width=95, anchor="center")
        scroll = ttk.Scrollbar(list_frame, command=self.db_tree.yview)
        self.db_tree.configure(yscrollcommand=scroll.set)
        self.db_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.db_tree.bind("<<TreeviewSelect>>", self._show_sticker_detail)
        self.db_detail_image = tk.Label(detail, text="Нет изображения", bg=PANEL_DARK,
                                        fg="#dfcfac", width=20, height=8, relief=tk.SUNKEN, bd=3)
        self.db_detail_image.pack(fill="x", pady=(5, 8))
        self.db_detail_name = tk.Label(detail, text="Выберите запись", bg=PANEL, fg=TEXT,
                                       font=("Segoe UI", 12, "bold"), wraplength=250)
        self.db_detail_name.pack(fill="x", anchor="w")
        self.db_detail_info = tk.Label(detail, text="", bg=PANEL, fg=MUTED, justify="left",
                                       anchor="w", wraplength=260)
        self.db_detail_info.pack(fill="x", anchor="w", pady=6)
        self._populate_database()

    def _build_history(self) -> None:
        toolbar = self._surface_frame(self.page)
        toolbar.pack(fill="x", pady=(0, 8))
        self._button(toolbar, "Экспорт CSV", self.export_history, small=True).pack(side="left")
        self._button(toolbar, "Обновить список", lambda: self.show_page("История"), small=True).pack(side="left", padx=6)
        history = self.history.load()
        tree = ttk.Treeview(self.page, columns=("timestamp", "a", "b", "delta", "status"), show="headings")
        for column, title, width in (("timestamp", "Время UTC", 180), ("a", "Сторона A, ★", 130),
                                     ("b", "Сторона B, ★", 130), ("delta", "B − A, ★", 130),
                                     ("status", "Оценка", 100)):
            tree.heading(column, text=title)
            tree.column(column, width=width, anchor="w" if column == "timestamp" else "center")
        tree.pack(fill="both", expand=True)
        self.history_tree = tree
        self.history_entries = {}
        for row in history:
            a, b = row.get("analysis", {}).get("side_a_range", "—"), row.get("analysis", {}).get("side_b_range", "—")
            analysis = row.get("analysis", {})
            iid = tree.insert("", "end", values=(row.get("timestamp", ""), a, b,
                                                   analysis.get("difference", "—"), analysis.get("status", "—")))
            self.history_entries[iid] = row
        tree.bind("<<TreeviewSelect>>", self._show_history_detail)
        self.history_detail = tk.Label(self.page, text="Выберите запись, чтобы увидеть предметы обеих сторон.",
                                       bg=PANEL, fg=TEXT, justify="left", anchor="w", wraplength=1100,
                                       relief=tk.SUNKEN, bd=2, padx=8, pady=7)
        self.history_detail.pack(fill="x", pady=(8, 0))
        tk.Label(self.page, text=f"Сохранено анализов: {len(history)}  •  кеш истории хранится локально",
                 bg=BG, fg=BG_MUTED, anchor="w").pack(fill="x", pady=5)

    def _show_history_detail(self, _event=None) -> None:
        if not hasattr(self, "history_tree") or not self._widget_alive(self.history_tree):
            return
        selected = self.history_tree.selection()
        if not selected:
            return
        row = self.history_entries.get(selected[0], {})
        def list_items(side: str) -> str:
            items = row.get(side, [])
            return ", ".join(f"{item.get('name', '?')} × {item.get('quantity', 0)}" for item in items) or "—"
        analysis = row.get("analysis", {})
        self.history_detail.configure(text=f"Время UTC: {row.get('timestamp', '—')}\n"
                                            f"A: {list_items('side_a')}\n"
                                            f"B: {list_items('side_b')}\n"
                                            f"Оценка: {analysis.get('status', '—')}  •  "
                                            f"Уверенность: {analysis.get('confidence', '—')}  •  "
                                            f"Demand: {analysis.get('demand_signal', '—')}")

    def _build_about(self) -> None:
        panel = self._panel(self.page, "О ПРОГРАММЕ")
        panel.pack(fill="x", anchor="n")
        text = (
            "Sticker Trade Analyzer 0.1.0\n\n"
            "Windows-приложение для оценки обменов стикерами Bee Swarm Simulator. "
            "Интерфейс использует Tkinter; захват экрана — MSS/Pillow; глобальные клавиши — Win32 RegisterHotKey.\n\n"
            "Цены и иконки: структурированные данные страницы BSS Values; при сбое страницы есть резервный BSS Index JSON API. "
            "Это community values, не гарантированные цены сделок и не официальный API Roblox/Onett. Диапазоны сохраняются как диапазоны.\n\n"
            "Сходство картинки не является обученной моделью. Неуверенные ячейки остаются неизвестными; "
            "проверьте распознанные предметы перед сделкой. Для точной калибровки нужны реальные снимки вашего UI.\n\n"
            "Исходный код: подготовлен как отдельный проект; референс интерфейса и стабильности — Revolution Macro."
        )
        tk.Label(panel, text=text, bg=PANEL, fg=TEXT, justify="left", wraplength=980,
                 font=("Segoe UI", 10), padx=12, pady=12).pack(anchor="w")
        self._button(panel, "Открыть BSS Values", lambda: self._open_url("https://bssmvalues.com/values/stickers"), small=True).pack(anchor="w", padx=12, pady=6)
        self._button(panel, "Открыть документацию API", lambda: self._open_url("https://bss-index.vercel.app/api/"), small=True).pack(anchor="w", padx=12, pady=3)
        self._button(panel, "Открыть Revolution Macro", lambda: self._open_url("https://github.com/nosyliam/revolution-macro/releases/tag/v0.9d-hotfix2"), small=True).pack(anchor="w", padx=12, pady=3)

    def _open_url(self, url: str) -> None:
        import webbrowser
        webbrowser.open(url)

    def _populate_database(self) -> None:
        if not hasattr(self, "db_tree") or not self._widget_alive(self.db_tree):
            return
        for item in self.db_tree.get_children():
            self.db_tree.delete(item)
        query = getattr(self, "search_var", tk.StringVar()).get().casefold()
        for sticker in self.database.items:
            if query and query not in sticker.name.casefold() and query not in sticker.category.casefold():
                continue
            price = _price_range(sticker)
            self.db_tree.insert("", "end", iid=sticker.slug, text=sticker.name,
                                values=(sticker.category, price, sticker.demand or "—"))

    def _filter_database(self) -> None:
        self._populate_database()

    def _show_sticker_detail(self, _event=None) -> None:
        selected = self.db_tree.selection()
        if not selected:
            return
        sticker = next((item for item in self.database.items if item.slug == selected[0]), None)
        if not sticker:
            return
        self.db_detail_name.configure(text=sticker.name)
        self.db_detail_info.configure(text=f"Категория: {sticker.category}\n"
                                           f"Стоимость: {_price_range(sticker)} ★\n"
                                           f"Demand: {sticker.demand or 'нет данных'}\n"
                                           f"Stability: {sticker.stability or 'нет данных'}\n"
                                           f"Изменение 7/30 дней: {_change(sticker.change_7d)} / {_change(sticker.change_30d)}\n"
                                           f"Обновлено источником: {sticker.source_updated_at or 'нет данных'}\n"
                                           f"Примечание: {sticker.note or 'нет'}\n"
                                           f"Источник: BSS Values")
        if sticker.image_path and Path(sticker.image_path).exists():
            try:
                with Image.open(sticker.image_path) as image:
                    image.thumbnail((170, 150), Image.Resampling.LANCZOS)
                    self.database_photo = ImageTk.PhotoImage(image.copy())
                self.db_detail_image.configure(image=self.database_photo, text="")
            except OSError:
                self.db_detail_image.configure(image="", text="Изображение недоступно")
        else:
            self.db_detail_image.configure(image="", text="Изображение не сохранено")

    def _build_home_after_database_change(self) -> None:
        if self.current_page == "Главная":
            self.show_page("Главная")

    def _render_offers(self) -> None:
        if not hasattr(self, "side_widgets") or not self._widget_alive(self.side_widgets["A"]["list"]):
            return
        rows: dict[str, list[tuple[Sticker, int]]] = {"A": [], "B": []}
        for side in ("A", "B"):
            widget = self.side_widgets[side]
            widget["list"].delete(0, tk.END)
            for slug, quantity in self.offer[side].items():
                item = next((candidate for candidate in self.database.items if candidate.slug == slug), None)
                if not item or quantity <= 0:
                    continue
                rows[side].append((item, quantity))
                demand = f"  •  {item.demand}" if item.demand else ""
                widget["list"].insert(tk.END, f"{item.name}  × {quantity}    {_price_range(item)} ★{demand}")
        analysis = analyze_trade(rows["A"], rows["B"])
        if not rows["A"] or not rows["B"]:
            self.result_title.configure(text="—  ОЖИДАНИЕ ОБЕИХ СТОРОН", fg=MUTED)
            self.result_values.configure(text=f"A: {_fmt_range(analysis.side_a.low, analysis.side_a.high)} ★    "
                                              f"B: {_fmt_range(analysis.side_b.low, analysis.side_b.high)} ★")
            self.result_detail.configure(text="Добавьте или распознайте предметы на обеих сторонах для W/F/L.")
            return
        self._show_analysis(analysis)

    def _show_analysis(self, result: TradeAnalysis) -> None:
        if not hasattr(self, "result_title"):
            return
        labels = {"W": "W  •  ВЫИГРЫШ ДЛЯ A", "F": "F  •  ПРИМЕРНО РАВНОЦЕННО", "L": "L  •  ПОТЕРЯ ДЛЯ A"}
        colors = {"W": GREEN, "F": BRASS, "L": RED}
        self.result_title.configure(text=labels[result.status], fg=colors[result.status])
        delta = _fmt_range(result.difference_low, result.difference_high)
        pct = "—" if result.percentage_difference is None else f"{result.percentage_difference:+.1f}%"
        self.result_values.configure(text=f"A: {_fmt_range(result.side_a.low, result.side_a.high)} ★    "
                                          f"B: {_fmt_range(result.side_b.low, result.side_b.high)} ★    "
                                          f"B − A: {delta} ★ ({pct})")
        extra = []
        if result.difference_low > 0:
            extra.append(f"Недоплата A: {_fmt_range(result.difference_low, result.difference_high)} ★ (получаемая сторона дороже)")
        elif result.difference_high < 0:
            extra.append(f"Переплата A: {_fmt_range(abs(result.difference_high), abs(result.difference_low))} ★")
        else:
            extra.append("Переплата/недоплата: диапазоны включают равновесие")
        if result.side_a.unpriced_count or result.side_b.unpriced_count:
            extra.append(f"Без цены: A {result.side_a.unpriced_count}, B {result.side_b.unpriced_count}")
        extra.extend([result.note, f"Уверенность: {result.confidence}. {result.demand_signal}."])
        self.result_detail.configure(text="  •  ".join(extra))

    def set_manual_item(self, side: str, name: str, quantity_text: str) -> None:
        item = self.database.by_name(name.strip())
        if not item:
            messagebox.showinfo("Стикер не найден", "Выберите стикер из списка базы.", parent=self.root)
            return
        try:
            quantity = int(quantity_text)
            if quantity < 1 or quantity > 999:
                raise ValueError
        except ValueError:
            messagebox.showerror("Количество", "Введите количество от 1 до 999.", parent=self.root)
            return
        self.locks[side][item.slug] = quantity
        self.offer[side][item.slug] = quantity
        self._render_offers()
        self._save_current_analysis()

    def remove_selected(self, side: str, listbox: tk.Listbox) -> None:
        selected = listbox.curselection()
        if not selected:
            return
        visible = [slug for slug, quantity in self.offer[side].items() if quantity > 0]
        index = selected[0]
        if index < len(visible):
            slug = visible[index]
            self.locks[side][slug] = 0
            self.offer[side].pop(slug, None)
            self._render_offers()
            self._save_current_analysis()

    def select_region(self, side: str) -> None:
        try:
            desktop = virtual_desktop()
            shot = capture(desktop)
        except Exception as exc:
            log.exception("Screen capture initialization failed")
            messagebox.showerror("Захват экрана", str(exc), parent=self.root)
            return
        overlay = tk.Toplevel(self.root)
        overlay.overrideredirect(True)
        overlay.attributes("-topmost", True)
        overlay.geometry(f"{desktop.width}x{desktop.height}{desktop.x:+d}{desktop.y:+d}")
        canvas = tk.Canvas(overlay, width=desktop.width, height=desktop.height,
                           highlightthickness=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)
        preview = shot.copy()
        preview.thumbnail((desktop.width, desktop.height), Image.Resampling.LANCZOS)
        # mss virtual desktop dimensions match the image on typical Windows scaling.
        if preview.size != (desktop.width, desktop.height):
            preview = shot.resize((desktop.width, desktop.height), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(preview)
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.create_rectangle(0, 0, desktop.width, desktop.height, fill="#12202b", stipple="gray50", outline="")
        canvas.create_image(0, 0, image=photo, anchor="nw")
        if self.detected_window:
            win = self.detected_window
            canvas.create_rectangle(win.x - desktop.x, win.y - desktop.y,
                                    win.x - desktop.x + win.width, win.y - desktop.y + win.height,
                                    outline="#70f1b2", width=4)
        canvas.create_text(24, 22, text=f"Выделите прямоугольник для стороны {side} • Escape — отмена",
                           anchor="nw", fill="white", font=("Segoe UI", 14, "bold"),
                           tags="help")
        origin: tuple[int, int] | None = None
        rect_id: int | None = None
        def down(event) -> None:
            nonlocal origin, rect_id
            origin = (event.x, event.y)
            if rect_id:
                canvas.delete(rect_id)
            rect_id = canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                               outline="#f4cf68", width=3)
        def move(event) -> None:
            if origin and rect_id:
                canvas.coords(rect_id, origin[0], origin[1], event.x, event.y)
        def up(event) -> None:
            if not origin:
                return
            left, right = sorted((origin[0], event.x))
            top, bottom = sorted((origin[1], event.y))
            if right - left < 50 or bottom - top < 50:
                messagebox.showinfo("Область слишком мала", "Выделите прямоугольник не менее 50×50.", parent=overlay)
                return
            region = Rect(desktop.x + left, desktop.y + top, right - left, bottom - top)
            if self.detected_window and not _contains_rect(self.detected_window, region):
                messagebox.showinfo("Область вне Roblox",
                                    "Выделите область слотов внутри окна Roblox.", parent=overlay)
                return
            if side == "A":
                self.settings.side_a_region = region
            else:
                self.settings.side_b_region = region
            overlay.destroy()
            self._save_settings(silent=True)
            if self.current_page == "Главная":
                self.roi_label.configure(text=self._region_summary())
                self._refresh_preview()
        def cancel(_event=None) -> None:
            overlay.destroy()
        canvas.bind("<ButtonPress-1>", down)
        canvas.bind("<B1-Motion>", move)
        canvas.bind("<ButtonRelease-1>", up)
        overlay.bind("<Escape>", cancel)
        overlay.focus_force()
        canvas._photo = photo

    def detect_roblox(self) -> None:
        windows = roblox_windows()
        if not windows:
            messagebox.showinfo("Roblox не найден", "Не найдено видимое окно с заголовком Roblox.", parent=self.root)
            return
        if len(windows) == 1:
            _, rect = windows[0]
        else:
            dialog = tk.Toplevel(self.root)
            dialog.title("Выберите окно Roblox")
            dialog.configure(bg=BG)
            dialog.transient(self.root)
            lb = tk.Listbox(dialog, width=70, height=min(8, len(windows)))
            lb.pack(padx=12, pady=12)
            for title, rect_item in windows:
                lb.insert(tk.END, f"{title}   ({rect_item.width}×{rect_item.height})")
            lb.selection_set(0)
            chosen: list[Rect] = []
            def apply() -> None:
                idx = lb.curselection()
                if idx:
                    chosen.append(windows[idx[0]][1])
                dialog.destroy()
            self._button(dialog, "Использовать", apply, small=True).pack(pady=(0, 10))
            self.root.wait_window(dialog)
            if not chosen:
                return
            rect = chosen[0]
        # Window detection supplies a safe starting rectangle; the two trade-side
        # areas are then selected independently for grid calibration.
        self.detected_window = rect
        stale = [item for item in (self.settings.side_a_region, self.settings.side_b_region)
                 if item and not _contains_rect(rect, item)]
        if stale:
            self.settings.side_a_region = None
            self.settings.side_b_region = None
            self._save_settings(silent=True)
        if self.current_page == "Главная":
            status = ("Сохранённые области были вне окна; выберите их заново. " if stale else "")
            self.roi_label.configure(text=f"Окно Roblox найдено: {rect.width}×{rect.height}. {status}Выберите области A и B внутри окна.")

    def scan_once(self) -> None:
        if not roblox_windows():
            self.roi_label.configure(text="Сначала откройте окно Roblox.")
            return
        threading.Thread(target=self._scan_worker, name="recognition-once", daemon=True).start()
        self._start_highlight(once=True)

    def start_recognition(self) -> None:
        if self.state == "Running":
            return
        if not roblox_windows():
            self._set_state("Error", "Откройте окно Roblox перед запуском.")
            if self.current_page != "Главная":
                self.show_page("Главная")
            return
        self.scan_stop.clear()
        self._set_state("Running")
        self._start_highlight()
        if not self.scan_thread or not self.scan_thread.is_alive():
            self.scan_thread = threading.Thread(target=self._scan_loop, name="recognition-loop", daemon=True)
            self.scan_thread.start()

    def _regions_match_open_roblox(self) -> bool:
        windows = [rect for _, rect in roblox_windows()]
        if not windows:
            return True
        regions = (self.settings.side_a_region, self.settings.side_b_region)
        if any(not region for region in regions):
            return False
        if any(_contains_rect(window, regions[0]) and _contains_rect(window, regions[1])
               for window in windows):
            return True
        self.settings.side_a_region = None
        self.settings.side_b_region = None
        self._save_settings(silent=True)
        messagebox.showinfo("Нужно выбрать области заново",
                            "Сохранённые области находятся вне окна Roblox. Нажмите «Найти Roblox», "
                            "затем выберите область A и область B заново.", parent=self.root)
        if self.current_page == "Главная" and hasattr(self, "roi_label"):
            self.roi_label.configure(text=self._region_summary())
        return False

    def toggle_pause(self) -> None:
        if self.state == "Running":
            self._set_state("Paused")
        elif self.state == "Paused":
            self._set_state("Running")
        else:
            self.start_recognition()

    def stop_recognition(self) -> None:
        self.scan_stop.set()
        if self.annotation_overlay:
            self.annotation_overlay.render([])
        self._set_state("Stopped")

    def _scan_loop(self) -> None:
        while not self.scan_stop.is_set():
            if self.state == "Running":
                self._scan_worker()
            self.scan_stop.wait(self.settings.scan_interval_seconds)

    def _vision(self) -> tuple[TradeWindow, ScreenDetector]:
        with self.vision_lock:
            if self.trade_window is None:
                self.trade_window = TradeWindow()
            if self.detector is None or self.detector_source is not self.database.items:
                self.detector_source = self.database.items
                self.detector = ScreenDetector(self.detector_source)
            return self.trade_window, self.detector

    def _grab(self, area: Rect):
        overlay = self.annotation_overlay
        if overlay is not None and not overlay.excluded:
            overlay.hide_for_capture()
            time.sleep(0.03)
        return capture(area).convert("RGB")

    def _scan_worker(self) -> None:
        try:
            windows = roblox_windows()
            if not windows:
                self.events.put(("trade_missing", "Окно Roblox не найдено."))
                return
            window = max((rect for _, rect in windows), key=lambda rect: rect.width * rect.height)
            screen = self._grab(window)
            frame = np.array(screen)
            trade_window, detector = self._vision()
            layout = trade_window.locate(frame)
            if not layout:
                self.events.put(("trade_missing", "Окно Trade Offer не подтверждено. Ожидаю трейд."))
                return
            sides, images, regions = [], [], []
            for zones in (layout.yours, layout.theirs):
                rows = []
                for zone in zones:
                    part = crop(frame, zone)
                    found = detector.detect(part, plain=True)
                    for item in found:
                        rows.append(Recognition(item.sticker, item.score, len(rows) + 1))
                    for _ in unknown_items(part, found):
                        rows.append(Recognition(None, 0.0, len(rows) + 1))
                main = max(zones, key=lambda z: z.width * z.height)
                sides.append(rows)
                images.append(screen.crop((main.x, main.y, main.x + main.width, main.y + main.height)))
                regions.append(Rect(window.x + main.x, window.y + main.y, main.width, main.height))
            count = len({item.slug for item in detector.items})
            self.events.put(("scan_result", (*images, *sides, count, *regions)))
        except Exception as exc:
            log.exception("Screen recognition failed")
            self.events.put(("scan_error", str(exc)))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "hotkey":
                    {"start": self.start_recognition, "pause": self.toggle_pause,
                     "stop": self.stop_recognition}.get(value, lambda: None)()
                elif kind == "hotkey_status":
                    self.footer_label.configure(text=f"{self._price_status()}  •  {value}")
                elif kind == "error":
                    self.footer_label.configure(text=f"{self._price_status()}  •  {value}")
                elif kind == "scan_result":
                    self._apply_scan(value)
                elif kind == "trade_missing":
                    self.offer = {"A": {}, "B": {}}
                    if self.current_page == "Главная" and hasattr(self, "side_widgets"):
                        self._render_offers()
                    if self.current_page == "Главная" and hasattr(self, "roi_label"):
                        self.roi_label.configure(text=value)
                elif kind == "preview_result":
                    if hasattr(self, "preview"):
                        self._display_preview(*value)
                elif kind == "scan_error":
                    self._set_state("Error", value)
                elif kind == "refresh_done":
                    count, stamp, source, silent = value
                    self.matcher = StickerMatcher(self.database.items)
                    self.footer_label.configure(text=f"Цены: {count} записей • {source} • изменение источника до {stamp}")
                    if hasattr(self, "templates_label") and self._widget_alive(self.templates_label):
                        self.templates_label.configure(text=self._template_status())
                    self._populate_database()
                    if self.current_page == "Главная":
                        self.show_page("Главная")
                    if not silent:
                        message = f"Загружено записей: {count}.\nИсточник: {source}.\nПоследнее изменение в источнике: {stamp}."
                        if source != "BSS Values page":
                            message += "\n\nСтраница BSS Values недоступна; у резервного индекса может отсутствовать категория Services."
                            messagebox.showwarning("Цены обновлены из резервного источника", message, parent=self.root)
                        else:
                            messagebox.showinfo("Цены обновлены", message, parent=self.root)
                elif kind == "refresh_error":
                    error, silent = value
                    self._refresh_in_progress = False
                    self.footer_label.configure(text=f"Не удалось обновить цены; используется кеш. {error}")
                    if not silent:
                        messagebox.showwarning("Обновление цен", f"Сеть недоступна или данные не прошли проверку.\n\n{error}", parent=self.root)
                elif kind == "images_done":
                    cached, total = value
                    self._refresh_in_progress = False
                    self.matcher = StickerMatcher(self.database.items)
                    if hasattr(self, "templates_label") and self._widget_alive(self.templates_label):
                        self.templates_label.configure(text=self._template_status())
                    self.footer_label.configure(text=f"Иконки в кеше: {cached}/{total}  •  {self._price_status()}")
        except queue.Empty:
            pass
        if self.root.winfo_exists():
            self.root.after(120, self._poll_events)

    def _apply_scan(self, value) -> None:
        image_a, image_b, found_a, found_b, templates, region_a, region_b = value
        self.offer = {"A": _aggregate_recognitions(found_a), "B": _aggregate_recognitions(found_b)}
        for side in ("A", "B"):
            for slug, quantity in self.locks[side].items():
                if quantity <= 0:
                    self.offer[side].pop(slug, None)
                else:
                    self.offer[side][slug] = quantity
        unknown_a = [f"Ячейка {row.cell}: не определён ({row.confidence:.0%})" for row in found_a if not row.sticker]
        unknown_b = [f"Ячейка {row.cell}: не определён ({row.confidence:.0%})" for row in found_b if not row.sticker]
        if self.current_page == "Главная" and hasattr(self, "side_widgets") and self._widget_alive(self.side_widgets["A"]["list"]):
            self.side_widgets["A"]["unknown"].configure(text="  •  ".join(unknown_a) if unknown_a else "")
            self.side_widgets["B"]["unknown"].configure(text="  •  ".join(unknown_b) if unknown_b else "")
            self._render_offers()
            self.templates_label.configure(text=f"Шаблонов иконок: {templates}  •  Неуверенные ячейки не подставлены автоматически.")
        if self.current_page == "Главная" and hasattr(self, "preview") and self._widget_alive(self.preview):
            self._display_preview(image_a, image_b)
        self._save_current_analysis()

    def _start_highlight(self, once: bool = False) -> None:
        if not self.settings.show_overlay:
            return
        if self.highlight_thread and self.highlight_thread.is_alive():
            return
        if self.annotation_overlay is None:
            self.annotation_overlay = ScreenOverlay(self.root, virtual_desktop())
        self.highlight_thread = threading.Thread(target=self._highlight_loop, args=(once,), daemon=True)
        self.highlight_thread.start()

    def _highlight_loop(self, once: bool) -> None:
        try:
            layout, checked = None, 0.0
            while once or (not self.scan_stop.is_set() and self.state in ("Running", "Paused")):
                if self.state == "Paused" and not once:
                    time.sleep(0.1)
                    continue
                if self.annotation_overlay is None or not self.settings.show_overlay:
                    break
                trade_window, detector = self._vision()
                desktop = virtual_desktop()
                frame = np.array(self._grab(desktop))
                zones = layout.yours + layout.theirs if layout else []
                if (time.monotonic() - checked > (3.0 if layout else 0.7)
                        or any(yellow_share(crop(frame, z)) < 0.3 for z in zones)):
                    layout, checked = trade_window.locate(frame), time.monotonic()
                    zones = layout.yours + layout.theirs if layout else []
                marks, badges, sides, unrecognized = [], [], [], False
                for side in ((layout.yours, layout.theirs) if layout else ()):
                    items = []
                    sides.append(items)
                    for zone in side:
                        part = crop(frame, zone)
                        found = detector.detect(part, plain=True)
                        unrecognized |= unexplained(zone, unknown_items(part, found), layout.totals)
                        for d in found:
                            items.append(d.sticker)
                            priced = d.sticker and (d.sticker.has_value or d.sticker.value_text)
                            marks.append((Rect(desktop.x + zone.x + d.rect.x, desktop.y + zone.y + d.rect.y,
                                               d.rect.width, d.rect.height),
                                          f"{_price_range(d.sticker)} ★" if priced else "стоимость неизвестна",
                                          d.sticker.name if d.sticker else "название неизвестно"))
                letter = judge(*sides, unrecognized) if layout else None
                if letter:
                    for side in (layout.yours, layout.theirs):
                        zone = max(side, key=lambda z: z.y + z.height)
                        spot = badge_spot(zone, layout.totals, frame.shape[0])
                        badges.append((Rect(desktop.x + spot.x, desktop.y + spot.y,
                                            spot.width, spot.height), letter))
                if not once and self.scan_stop.is_set():
                    break
                self.marks = (marks, badges)
                if once:
                    break
                time.sleep(0.05)
        except Exception:
            log.exception("Highlight loop failed")

    def _draw_marks(self) -> None:
        marks, self.marks = self.marks, None
        if marks is not None and self.annotation_overlay:
            active = self.settings.show_overlay and self.state != "Stopped"
            once = self.state not in ("Running", "Paused")
            self.annotation_overlay.render(*(marks if active or (once and self.settings.show_overlay) else ([],)))
        self.root.after(30, self._draw_marks)

    def _display_preview(self, image_a: Image.Image, image_b: Image.Image) -> None:
        height = 190
        gap = 10
        max_width = 420
        def fit(image: Image.Image) -> Image.Image:
            result = image.copy()
            result.thumbnail((max_width // 2 - gap, height), Image.Resampling.LANCZOS)
            return result
        first, second = fit(image_a), fit(image_b)
        width = max(first.width + second.width + gap, 200)
        combined = Image.new("RGB", (width, max(first.height, second.height) + 24), "#101820")
        combined.paste(first, (0, 22))
        combined.paste(second, (first.width + gap, 22))
        draw = ImageDraw.Draw(combined)
        draw.text((4, 4), "SIDE A", fill="#e2c16b")
        draw.text((first.width + gap + 4, 4), "SIDE B", fill="#e2c16b")
        combined.thumbnail((420, 214), Image.Resampling.LANCZOS)
        self.preview_photo = ImageTk.PhotoImage(combined)
        self.preview.configure(image=self.preview_photo, text="", height=0)

    def _refresh_preview(self) -> None:
        if (not self.settings.side_a_region or not self.settings.side_b_region or
                not hasattr(self, "preview") or not self._widget_alive(self.preview)):
            return
        self.roi_label.configure(text=self._region_summary())
        threading.Thread(target=self._preview_worker, daemon=True).start()

    def _preview_worker(self) -> None:
        try:
            a = capture(self.settings.side_a_region)
            b = capture(self.settings.side_b_region)
            self.events.put(("preview_result", (a, b)))
        except Exception as exc:
            log.exception("Preview capture failed")
            self.events.put(("scan_error", str(exc)))

    def refresh_prices(self, silent: bool = False) -> None:
        if self._refresh_in_progress:
            return
        self._refresh_in_progress = True
        if hasattr(self, "footer_label"):
            self.footer_label.configure(text="Обновляю цены и локальный кеш иконок…")
        def run() -> None:
            try:
                result = self.database.refresh()
                self.events.put(("refresh_done", (*result, silent)))
                cached, total = self.database.download_images()
                self.events.put(("images_done", (cached, total)))
            except Exception as exc:
                log.exception("Value refresh failed")
                self.events.put(("refresh_error", (str(exc), silent)))
        threading.Thread(target=run, name="price-refresh", daemon=True).start()

    def _cache_is_stale(self) -> bool:
        if not self.database.updated_at:
            return True
        try:
            from datetime import datetime, timezone
            stamp = datetime.fromisoformat(self.database.updated_at.replace("Z", "+00:00"))
            return (datetime.now(timezone.utc) - stamp).total_seconds() > self.settings.price_update_hours * 3600
        except ValueError:
            return True

    def save_settings(self) -> None:
        try:
            old_theme = self.settings.theme
            hotkeys = {key: value.get() for key, value in self.hotkey_vars.items()}
            if len(set(hotkeys.values())) != len(hotkeys):
                raise ValueError("Каждая команда должна иметь отдельную клавишу F1–F12.")
            settings = Settings(
                self.settings.side_a_region, self.settings.side_b_region,
                int(self.cols_var.get()), int(self.rows_var.get()), float(self.interval_var.get()),
                float(self.threshold_var.get()), self.update_var.get(), int(self.hours_var.get()),
                hotkeys, self.top_var.get(), self.compact_var.get(),
                THEME_KEYS[self.theme_var.get()], self.overlay_var.get())
            settings.validate()
            self.settings = settings
            self.settings.save()
            if not self.settings.show_overlay and self.annotation_overlay:
                self.annotation_overlay.render([])
            self.root.attributes("-topmost", self.settings.always_on_top)
            self.root.geometry("900x620" if self.settings.compact_mode else "980x680")
            self.hotkeys.stop()
            self.hotkeys = GlobalHotkeys(self.settings.hotkeys or {}, self.events)
            self.hotkeys.start()
            if old_theme != self.settings.theme:
                self._rebuild_shell()
            elif self.current_page == "Главная":
                self.show_page("Главная")
            self.footer_label.configure(text="Настройки сохранены.")
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Настройки", str(exc), parent=self.root)

    def _save_settings(self, silent: bool = False) -> None:
        try:
            self.settings.save()
            if not silent:
                self.footer_label.configure(text="Настройки сохранены.")
        except (OSError, ValueError) as exc:
            log.exception("Settings save failed")
            if not silent:
                messagebox.showerror("Настройки", str(exc), parent=self.root)

    def _set_state(self, state: str, detail: str = "") -> None:
        self.state = state
        colors = {"Stopped": ("● STOPPED", "#e6cf9c"), "Running": ("● RUNNING", "#8ad69d"),
                  "Paused": ("Ⅱ PAUSED", "#f0cf76"), "Error": ("● ERROR", "#f08f83")}
        text, color = colors.get(state, (state.upper(), "#e6cf9c"))
        if hasattr(self, "state_label"):
            self.state_label.configure(text=text, fg=color)
        if detail and hasattr(self, "footer_label"):
            self.footer_label.configure(text=detail)

    def _rebuild_shell(self) -> None:
        page = self.current_page
        if self.annotation_overlay:
            self.annotation_overlay.close()
            self.annotation_overlay = None
        _set_palette(self.settings.theme)
        self.surface_photo = ImageTk.PhotoImage(_texture(1280, 880, self.settings.theme))
        self.leather_photo = ImageTk.PhotoImage(_leather_texture())
        for child in self.root.winfo_children():
            child.destroy()
        self.root.configure(bg=BG)
        self._style()
        self._build_shell()
        self.show_page(page)

    def _save_current_analysis(self) -> None:
        if not hasattr(self, "result_title"):
            return
        rows: dict[str, list[tuple[Sticker, int]]] = {"A": [], "B": []}
        for side in ("A", "B"):
            for slug, quantity in self.offer[side].items():
                item = next((candidate for candidate in self.database.items if candidate.slug == slug), None)
                if item and quantity > 0:
                    rows[side].append((item, quantity))
        analysis = analyze_trade(rows["A"], rows["B"])
        key = repr((sorted(self.offer["A"].items()), sorted(self.offer["B"].items()), analysis.status,
                    analysis.side_a.low, analysis.side_a.high, analysis.side_b.low, analysis.side_b.high))
        if key == self.last_history_key or not rows["A"] or not rows["B"]:
            return
        self.last_history_key = key
        payload = {
            "status": analysis.status, "confidence": analysis.confidence,
            "side_a_range": _fmt_range(analysis.side_a.low, analysis.side_a.high),
            "side_b_range": _fmt_range(analysis.side_b.low, analysis.side_b.high),
            "difference": _fmt_range(analysis.difference_low, analysis.difference_high),
            "demand_signal": analysis.demand_signal,
        }
        sides = {side: [{"name": sticker.name, "slug": sticker.slug, "quantity": qty}
                        for sticker, qty in rows[side]] for side in ("A", "B")}
        self.history.add(sides["A"], sides["B"], payload)

    def export_history(self) -> None:
        destination = filedialog.asksaveasfilename(parent=self.root, title="Экспорт истории",
                                                   defaultextension=".csv",
                                                   filetypes=[("CSV", "*.csv")],
                                                   initialfile="sticker_trade_history.csv")
        if not destination:
            return
        try:
            count = self.history.export_csv(Path(destination))
            messagebox.showinfo("Экспорт готов", f"Сохранено строк: {count}.", parent=self.root)
        except OSError as exc:
            messagebox.showerror("Экспорт", str(exc), parent=self.root)

    def _region_summary(self) -> str:
        def label(side: str, rect: Rect | None) -> str:
            return f"{side}: не выбрана" if not rect else f"{side}: x={rect.x}, y={rect.y}, {rect.width}×{rect.height}"
        return label("A", self.settings.side_a_region) + "\n" + label("B", self.settings.side_b_region)

    def _template_status(self) -> str:
        cached = sum(bool(item.image_path and Path(item.image_path).exists()) for item in self.database.items)
        return f"Шаблоны: {cached}/{len(self.database.items)} • распознаватель: сходство иконок, порог {self.settings.confidence_threshold:.0%}"

    def _price_status(self) -> str:
        if not self.database.updated_at:
            return "База цен: нет локального кеша"
        return (f"Локальный кеш: {len(self.database.items)} записей • {self.database.source} • "
                f"изменение источника: {self.database.source_updated_at or 'неизвестно'} • "
                f"получен: {self.database.updated_at}")

    @staticmethod
    def _widget_alive(widget: tk.Widget) -> bool:
        try:
            return bool(widget.winfo_exists())
        except tk.TclError:
            return False

    def close(self) -> None:
        self.scan_stop.set()
        self.hotkeys.stop()
        if self.annotation_overlay:
            self.annotation_overlay.close()
        self.root.destroy()


def _aggregate_recognitions(results) -> dict[str, int]:
    counts = Counter(result.sticker.slug for result in results if result.sticker)
    return dict(counts)


def _price_range(item: Sticker) -> str:
    if not item.has_value:
        return _display_value_text(item.value_text) if item.value_text else "нет цены"
    if item.value_low == item.value_high:
        return _number(item.value_low)
    return f"{_number(item.value_low)}–{_number(item.value_high)}"


def _contains_rect(outer: Rect, inner: Rect) -> bool:
    return (inner.x >= outer.x and inner.y >= outer.y and
            inner.x + inner.width <= outer.x + outer.width and
            inner.y + inner.height <= outer.y + outer.height)


def _fmt_range(low: float, high: float) -> str:
    return _number(low) if abs(low - high) < 1e-8 else f"{_number(low)}–{_number(high)}"


def _number(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _change(value: float | None) -> str:
    return "нет данных" if value is None else f"{value:+.1f}%"


def _display_value_text(value: str) -> str:
    return value.replace(">=", "≥").replace("{", "").replace("}", "").replace("+", " + ")
