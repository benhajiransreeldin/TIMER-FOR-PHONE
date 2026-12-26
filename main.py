"""تطبيق رياضي بمكتبة Flet: تقويم + مؤقت + موسيقى/فيديو في الخلفية + صور تحفيزية."""
import asyncio
import calendar
import json
import math
import os
import random
import shutil
import struct
import time
import uuid
import wave
from datetime import date
from pathlib import Path

import flet as ft
import flet_audio as fa
import flet_video as fv

# مجلد دائم للبيانات (يوفره Flet على الهاتف)
STORE = Path(os.getenv("FLET_APP_STORAGE_DATA") or Path.home() / ".fit_app")
DATA_FILE = STORE / "data.json"

MONTHS = ["جانفي", "فيفري", "مارس", "أفريل", "ماي", "جوان",
          "جويلية", "أوت", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
WEEKDAYS = ["أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت"]

# ───────────────────────── نظام الألوان والتأثيرات (أسود / أبيض / رمادي + زجاجي) ─────────────────────────
BG_COLOR = "#070707"
GLASS_CARD = "#1A1A1A"
GLASS_CARD_ALT = "#242424"
GLASS_ELEVATED = "#2E2E2E"
BORDER_GLASS = "#5A5A5A"
BORDER_SUBTLE = "#383838"
NAV_GLASS = "#121212"
WHITE = "#FFFFFF"
SILVER = "#D4D4D4"
BLACK = "#070707"
TEXT_SECONDARY = "#B5B5B5"
TEXT_MUTED = "#767676"


def glass_shadow(blur=26, spread=0, y=10, alpha=0.55):
    return [
        ft.BoxShadow(
            blur_radius=blur,
            spread_radius=spread,
            color=ft.Colors.with_opacity(alpha, "#000000"),
            offset=ft.Offset(0, y),
        ),
        ft.BoxShadow(
            blur_radius=12,
            spread_radius=0,
            color=ft.Colors.with_opacity(0.08, "#FFFFFF"),
            offset=ft.Offset(0, -1),
        ),
    ]


def glass_card(content, *, padding=14, radius=22, alt=False, border_color=None, shadow=True):
    return ft.Container(
        content=content,
        bgcolor=ft.Colors.with_opacity(0.78 if not alt else 0.86, GLASS_CARD_ALT if alt else GLASS_CARD),
        border_radius=radius,
        border=ft.Border.all(1, ft.Colors.with_opacity(0.55, border_color or BORDER_GLASS)),
        shadow=glass_shadow() if shadow else None,
        padding=padding,
    )


def load_data():
    data = {"days": [], "tasks": {}, "images": [], "tracks": [], "wallpaper": None, "language": "ar"}
    try:
        loaded = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            data.update(loaded)
    except (OSError, ValueError):
        pass
    data.setdefault("days", [])
    data.setdefault("tasks", {})
    data.setdefault("images", [])
    data.setdefault("tracks", [])
    data.setdefault("wallpaper", None)
    data.setdefault("language", "ar")
    return data


def save_data(data):
    STORE.mkdir(parents=True, exist_ok=True)
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA_FILE)


def import_file(picked, folder):
    """ينسخ الملف المختار إلى مجلد التطبيق حتى لا يضيع."""
    dest_dir = STORE / folder
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{uuid.uuid4().hex[:8]}_{picked.name}"
    shutil.copy(picked.path, dest)
    return str(dest)


def remove_stored_file(path_str):
    if not path_str:
        return
    try:
        p = Path(path_str)
        if p.exists() and STORE in p.resolve().parents:
            p.unlink(missing_ok=True)
    except OSError:
        pass


def safe_update(control):
    if control is None:
        return
    try:
        if control.page is not None:
            control.update()
    except (RuntimeError, Exception):
        pass


def make_alarm():
    """يولد صوت التنبيه، فلا نحتاج إلى ملف خارجي."""
    path = STORE / "alarm.wav"
    if not path.exists():
        STORE.mkdir(parents=True, exist_ok=True)
        rate = 22050
        frames = bytearray()
        for i in range(rate * 3):
            on = (i / rate) % 0.5 < 0.3
            value = int(22000 * math.sin(2 * math.pi * 880 * i / rate)) if on else 0
            frames += struct.pack("<h", value)
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(bytes(frames))
    return str(path)


def fmt(seconds, tenths=False):
    total = int(seconds * 10)
    s, t = divmod(total, 10)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    text = f"{h}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}"
    return f"{text}.{t}" if tenths else text


def is_direct(f):
    """رابط ملف مباشر (وليس قائمة m3u8/dash) لأن مشغل الصوت يتعامل معه أفضل."""
    return 1 if str(f.get("protocol", "")) in ("https", "http") else 0


def extract_media_streams(url):
    """
    يعيد (رابط الصوت، رابط الفيديو، العنوان، ترويسات HTTP للفيديو).
    يستخرج مسارات YouTube:
    - إذا وجد صيغة تجمع الصوت والصورة، يعيد الرابط نفسه للصوت والفيديو.
    - إذا لم توجد صيغة مدمجة، يعيد رابط صوت منفصل ورابط فيديو منفصل.
    """
    import yt_dlp

    base_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
    }

    info = None
    last_err = None
    for fmt_selector in (None, "best", "bestvideo+bestaudio/best"):
        opts = dict(base_opts)
        if fmt_selector:
            opts["format"] = fmt_selector
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if info:
                break
        except Exception as ex:
            last_err = ex

    if not info:
        raise RuntimeError(last_err or "yt-dlp failed to extract info")

    title = info.get("title") or "YouTube"
    formats = info.get("formats") or []

    # أفضل صيغة progressive: صوت وصورة في رابط واحد.
    progressive = [
        f for f in formats
        if f.get("url")
        and f.get("acodec") not in (None, "none")
        and f.get("vcodec") not in (None, "none")
    ]

    if progressive:
        best = max(
            progressive,
            key=lambda f: (
                is_direct(f),
                1 if f.get("ext") == "mp4" else 0,
                1 if str(f.get("vcodec", "")).startswith("avc1") else 0,
                f.get("height") or 0,
                f.get("tbr") or 0,
            ),
        )
        # نفس الرابط مهم: لا نشغّل صوتاً منفصلاً فوق صوت الفيديو المدمج.
        return best["url"], best["url"], title, best.get("http_headers")

    # لا توجد صيغة مدمجة: نختار فيديو وصوتاً منفصلين.
    video_only = [
        f for f in formats
        if f.get("url")
        and f.get("vcodec") not in (None, "none")
        and f.get("acodec") == "none"
    ]
    audio_only = [
        f for f in formats
        if f.get("url")
        and f.get("acodec") not in (None, "none")
        and f.get("vcodec") == "none"
    ]

    video_url, headers = None, info.get("http_headers")
    if video_only:
        best_video = max(
            video_only,
            key=lambda f: (
                1 if f.get("ext") == "mp4" else 0,
                1 if str(f.get("vcodec", "")).startswith("avc1") else 0,
                f.get("height") or 0,
                f.get("tbr") or 0,
            ),
        )
        video_url = best_video["url"]
        headers = best_video.get("http_headers") or headers

    audio_url = None
    if audio_only:
        best_audio = max(
            audio_only,
            key=lambda f: (
                is_direct(f),
                1 if f.get("ext") in ("m4a", "mp4") else 0,
                f.get("abr") or 0,
            ),
        )
        audio_url = best_audio["url"]

    # بعض المواقع تعيد رابطاً مباشراً واحداً فقط.
    if not video_url and info.get("url"):
        video_url = info["url"]
    if not audio_url and video_url:
        audio_url = video_url

    if not audio_url and not video_url:
        raise RuntimeError("No playable stream URL found")

    return audio_url or video_url, video_url, title, headers


# ───────────────────────── التقويم ─────────────────────────
class CalendarView(ft.Column):
    def __init__(self, data):
        super().__init__(spacing=10, scroll=ft.ScrollMode.AUTO, expand=True)
        self.store = data
        self.year, self.month = date.today().year, date.today().month
        self.selected_day = date.today().isoformat()
        self.build_month()

    def build_month(self):
        def cell(content, **kw):
            height = kw.pop("height", 40)
            return ft.Container(
                content,
                expand=True,
                height=height,
                alignment=ft.Alignment.CENTER,
                border_radius=13,
                **kw,
            )

        def nav_btn(icon, step):
            return ft.Container(
                ft.IconButton(
                    icon,
                    icon_color=WHITE,
                    icon_size=20,
                    rtl=False,
                    on_click=lambda e: self.move(step),
                ),
                bgcolor=ft.Colors.with_opacity(0.85, GLASS_ELEVATED),
                border_radius=13,
                border=ft.Border.all(1, ft.Colors.with_opacity(0.5, BORDER_GLASS)),
                shadow=glass_shadow(blur=14, y=4, alpha=0.45),
                width=40,
                height=40,
                alignment=ft.Alignment.CENTER,
            )

        header = ft.Row([
            nav_btn(ft.Icons.CHEVRON_LEFT, -1),
            ft.Container(
                ft.Text(
                    f"{MONTHS[self.month - 1]} {self.year}",
                    size=17,
                    weight=ft.FontWeight.W_700,
                    color=WHITE,
                ),
                padding=ft.Padding.symmetric(horizontal=18, vertical=7),
                bgcolor=ft.Colors.with_opacity(0.7, GLASS_CARD_ALT),
                border_radius=999,
                border=ft.Border.all(1, ft.Colors.with_opacity(0.45, BORDER_GLASS)),
            ),
            nav_btn(ft.Icons.CHEVRON_RIGHT, 1),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

        weekdays_row = ft.Row([
            cell(ft.Text(d, size=11, weight=ft.FontWeight.W_600, color=TEXT_SECONDARY), height=28)
            for d in WEEKDAYS
        ], spacing=4)

        grid_rows = [header, weekdays_row]

        for week in calendar.Calendar(firstweekday=6).monthdayscalendar(self.year, self.month):
            cells = []
            for day in week:
                if not day:
                    cells.append(cell(None))
                    continue
                key = date(self.year, self.month, day).isoformat()
                done = key in self.store["days"]
                today = key == date.today().isoformat()
                cells.append(cell(
                    ft.Text(
                        str(day),
                        size=13,
                        weight=ft.FontWeight.BOLD if (done or today) else ft.FontWeight.W_500,
                        color=BLACK if done else WHITE,
                    ),
                    bgcolor=WHITE if done else ft.Colors.with_opacity(0.72, GLASS_CARD_ALT),
                    border=ft.Border.all(
                        1.5 if (today or done) else 1,
                        WHITE if (today or done) else ft.Colors.with_opacity(0.35, BORDER_SUBTLE),
                    ),
                    shadow=glass_shadow(blur=12, y=3, alpha=0.35) if done else None,
                    on_click=lambda e, k=key: self.select_day(k),
                ))
            grid_rows.append(ft.Row(cells, spacing=4))

        card = glass_card(ft.Column(grid_rows, spacing=6), padding=14, radius=24)

        prefix = f"{self.year}-{self.month:02}"
        count = sum(d.startswith(prefix) for d in self.store["days"])

        stats_bar = glass_card(
            ft.Row([
                ft.Row([
                    ft.Container(
                        ft.Icon(ft.Icons.FITNESS_CENTER, color=WHITE, size=16),
                        width=32,
                        height=32,
                        border_radius=10,
                        bgcolor=ft.Colors.with_opacity(0.8, GLASS_ELEVATED),
                        border=ft.Border.all(1, ft.Colors.with_opacity(0.45, BORDER_GLASS)),
                        alignment=ft.Alignment.CENTER,
                    ),
                    ft.Text("أيام التمرين هذا الشهر", size=13, color=SILVER),
                ], spacing=10),
                ft.Container(
                    ft.Text(f"{count}", size=14, weight=ft.FontWeight.BOLD, color=BLACK),
                    bgcolor=WHITE,
                    padding=ft.Padding.symmetric(horizontal=13, vertical=4),
                    border_radius=999,
                    shadow=glass_shadow(blur=12, y=3, alpha=0.35),
                ),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            padding=ft.Padding.symmetric(horizontal=14, vertical=10),
            radius=18,
            alt=True,
        )

        hint = ft.Text(
            "اضغط على أي يوم لتسجيل أو إلغاء التمرين",
            size=11,
            color=TEXT_MUTED,
            text_align=ft.TextAlign.CENTER,
        )

        task_input = ft.TextField(
            hint_text="أضف مهمة لهذا اليوم",
            dense=True,
            expand=True,
            bgcolor=ft.Colors.with_opacity(0.85, GLASS_CARD_ALT),
            border_color=ft.Colors.with_opacity(0.45, BORDER_GLASS),
            focused_border_color=WHITE,
            color=WHITE,
            border_radius=14,
        )

        def add_task(e):
            text = task_input.value.strip() if task_input.value else ""
            if not text:
                return
            day_tasks = self.store["tasks"].setdefault(self.selected_day, [])
            day_tasks.append({"text": text, "done": False})
            save_data(self.store)
            task_input.value = ""
            self.build_month()
            safe_update(self)

        task_rows = []
        for idx, task in enumerate(self.store["tasks"].get(self.selected_day, [])):
            def toggle_task(e, task_idx=idx):
                tasks = self.store["tasks"].get(self.selected_day, [])
                if 0 <= task_idx < len(tasks):
                    tasks[task_idx]["done"] = e.control.value
                    save_data(self.store)

            def remove_task(e, task_idx=idx):
                tasks = self.store["tasks"].get(self.selected_day, [])
                if 0 <= task_idx < len(tasks):
                    tasks.pop(task_idx)
                    if not tasks:
                        self.store["tasks"].pop(self.selected_day, None)
                    save_data(self.store)
                    self.build_month()
                    safe_update(self)

            task_rows.append(ft.Row([
                ft.Checkbox(
                    value=task.get("done", False),
                    active_color=WHITE,
                    check_color=BLACK,
                    on_change=toggle_task,
                ),
                ft.Text(
                    task.get("text", ""),
                    expand=True,
                    size=13,
                    color=TEXT_SECONDARY,
                    style=ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH if task.get("done") else None),
                ),
                ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_color=TEXT_SECONDARY, tooltip="حذف المهمة", on_click=remove_task),
            ], spacing=4))

        tasks_card = glass_card(
            ft.Column([
                ft.Text(f"مهام {self.selected_day}", size=15, weight=ft.FontWeight.W_700, color=WHITE),
                ft.Row([
                    task_input,
                    ft.IconButton(
                        ft.Icons.ADD,
                        icon_color=BLACK,
                        bgcolor=WHITE,
                        tooltip="إضافة مهمة",
                        on_click=add_task,
                    ),
                ], spacing=8),
                *task_rows,
            ], spacing=8),
            padding=14,
            radius=20,
            alt=True,
        )

        self.controls = [card, stats_bar, hint, tasks_card]

    def move(self, step):
        y, m = divmod(self.year * 12 + self.month - 1 + step, 12)
        self.year, self.month = y, m + 1
        self.build_month()
        safe_update(self)

    def select_day(self, key):
        self.selected_day = key
        days = self.store["days"]
        days.remove(key) if key in days else days.append(key)
        save_data(self.store)
        self.build_month()
        safe_update(self)


# ───────────────────────── المؤقت ─────────────────────────
class TimerPanel(ft.Container):
    def __init__(self, app_page, on_tick=None):
        super().__init__(
            bgcolor=ft.Colors.with_opacity(0.8, GLASS_CARD),
            border_radius=24,
            border=ft.Border.all(1, ft.Colors.with_opacity(0.55, BORDER_GLASS)),
            shadow=glass_shadow(blur=28, y=12, alpha=0.6),
            padding=16,
        )
        self.app_page = app_page
        self.on_tick = on_tick
        self.mode = "down"
        self.down_left = 0.0
        self.down_end = None
        self.up_saved = 0.0
        self.up_start = None
        self.laps = []
        self.ticking = False
        self.alarm = fa.Audio(src=make_alarm(), release_mode=fa.ReleaseMode.STOP)

        self.selector = ft.SegmentedButton(
            selected=["down"],
            show_selected_icon=False,
            on_change=self.change_mode,
            style=ft.ButtonStyle(
                bgcolor={
                    ft.ControlState.SELECTED: WHITE,
                    ft.ControlState.DEFAULT: ft.Colors.with_opacity(0.8, GLASS_CARD_ALT),
                },
                color={
                    ft.ControlState.SELECTED: BLACK,
                    ft.ControlState.DEFAULT: SILVER,
                },
                side={ft.ControlState.DEFAULT: ft.BorderSide(1, ft.Colors.with_opacity(0.45, BORDER_GLASS))},
            ),
            segments=[
                ft.Segment(value="down", label=ft.Text("عد تنازلي", size=12, weight=ft.FontWeight.W_600)),
                ft.Segment(value="up", label=ft.Text("عداد تصاعدي", size=12, weight=ft.FontWeight.W_600)),
            ],
        )

        self.clock = ft.Text(
            "00:00",
            size=52,
            weight=ft.FontWeight.BOLD,
            color=WHITE,
            rtl=False,
        )

        clock_pill = ft.Container(
            content=self.clock,
            padding=ft.Padding.symmetric(horizontal=26, vertical=6),
            border_radius=20,
            bgcolor=ft.Colors.with_opacity(0.65, BG_COLOR),
            border=ft.Border.all(1, ft.Colors.with_opacity(0.4, BORDER_GLASS)),
            shadow=glass_shadow(blur=16, y=5, alpha=0.45),
        )

        number = dict(
            width=96,
            text_align=ft.TextAlign.CENTER,
            dense=True,
            bgcolor=ft.Colors.with_opacity(0.85, GLASS_CARD_ALT),
            border_color=ft.Colors.with_opacity(0.45, BORDER_GLASS),
            focused_border_color=WHITE,
            color=WHITE,
            label_style=ft.TextStyle(color=TEXT_SECONDARY, size=12),
            border_radius=14,
            keyboard_type=ft.KeyboardType.NUMBER,
            input_filter=ft.NumbersOnlyInputFilter(),
        )
        self.minutes = ft.TextField(label="دقيقة", value="1", **number)
        self.seconds = ft.TextField(label="ثانية", value="0", **number)
        self.inputs = ft.Row(
            [self.minutes, ft.Text(":", size=22, color=SILVER, weight=ft.FontWeight.BOLD), self.seconds],
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=8,
        )

        self.lap_list = ft.ListView(height=84, spacing=5, visible=False)

        self.start_btn = ft.FilledButton(
            "ابدأ",
            icon=ft.Icons.PLAY_ARROW,
            on_click=self.start_pause,
            style=ft.ButtonStyle(
                bgcolor=WHITE,
                color=BLACK,
                shape=ft.RoundedRectangleBorder(radius=15),
                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
            ),
        )
        self.lap_btn = ft.OutlinedButton(
            "لاب",
            icon=ft.Icons.FLAG,
            on_click=self.lap,
            visible=False,
            disabled=True,
            style=ft.ButtonStyle(
                color=WHITE,
                bgcolor=ft.Colors.with_opacity(0.65, GLASS_ELEVATED),
                side=ft.BorderSide(1, ft.Colors.with_opacity(0.5, BORDER_GLASS)),
                shape=ft.RoundedRectangleBorder(radius=15),
            ),
        )
        self.reset_btn = ft.TextButton(
            "تصفير",
            on_click=self.reset,
            style=ft.ButtonStyle(color=TEXT_SECONDARY),
        )

        self.content = ft.Column([
            self.selector,
            clock_pill,
            self.inputs,
            self.lap_list,
            ft.Row([self.start_btn, self.lap_btn, self.reset_btn],
                   alignment=ft.MainAxisAlignment.CENTER, spacing=10),
        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10, tight=True)

    def elapsed(self):
        return self.up_saved + (time.time() - self.up_start if self.up_start else 0)

    def remaining(self):
        return max(0.0, self.down_end - time.time()) if self.down_end else self.down_left

    @property
    def running(self):
        return (self.down_end if self.mode == "down" else self.up_start) is not None

    def refresh(self):
        down = self.mode == "down"
        if down:
            left = self.remaining()
            self.clock.value = fmt(math.ceil(left))
        else:
            self.clock.value = fmt(self.elapsed(), tenths=True)
        self.inputs.visible = down and not self.running and self.down_left == 0
        self.lap_list.visible = not down and bool(self.laps)
        self.lap_btn.visible = not down
        self.lap_btn.disabled = self.up_start is None
        self.start_btn.content = "إيقاف" if self.running else "ابدأ"
        self.start_btn.icon = ft.Icons.PAUSE if self.running else ft.Icons.PLAY_ARROW
        if self.on_tick:
            self.on_tick(self.clock.value)
        safe_update(self)

    def change_mode(self, e):
        self.mode = list(self.selector.selected)[0]
        self.refresh()

    async def start_pause(self, e):
        await self.alarm.release()
        if self.mode == "down":
            if self.down_end:
                self.down_left, self.down_end = self.remaining(), None
            else:
                if self.down_left <= 0:
                    self.down_left = (int(self.minutes.value or 0) * 60
                                      + int(self.seconds.value or 0))
                if self.down_left <= 0:
                    self.app_page.show_dialog(ft.SnackBar(
                        ft.Text("اكتب الوقت أولاً", color=BLACK),
                        bgcolor=WHITE,
                    ))
                    return
                self.down_end = time.time() + self.down_left
        elif self.up_start:
            self.up_saved, self.up_start = self.elapsed(), None
        else:
            self.up_start = time.time()
        self.refresh()
        if self.running:
            self.app_page.run_task(self.tick)

    async def tick(self):
        if self.ticking:
            return
        self.ticking = True
        try:
            while self.down_end or self.up_start:
                if self.down_end and time.time() >= self.down_end:
                    self.down_end, self.down_left = None, 0.0
                    self.refresh()
                    await self.finished()
                elif self.running:
                    self.refresh()
                await asyncio.sleep(0.1)
        finally:
            self.ticking = False

    async def finished(self):
        self.app_page.show_dialog(ft.SnackBar(
            ft.Text("انتهى الوقت!", color=BLACK, weight=ft.FontWeight.BOLD),
            bgcolor=WHITE,
        ))
        try:
            await self.alarm.play()
            await ft.HapticFeedback().vibrate()
        except Exception as ex:
            print("alarm:", ex)

    def lap(self, e):
        now = self.elapsed()
        previous = self.laps[-1] if self.laps else 0
        self.laps.append(now)
        self.lap_list.controls.insert(0, ft.Container(
            content=ft.Row([
                ft.Text(f"لاب {len(self.laps)}", size=12, color=TEXT_SECONDARY),
                ft.Text(f"+{fmt(now - previous, True)}", size=12, color=WHITE,
                        weight=ft.FontWeight.BOLD, rtl=False),
                ft.Text(fmt(now, True), size=12, color=TEXT_SECONDARY, rtl=False),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            bgcolor=ft.Colors.with_opacity(0.8, GLASS_CARD_ALT),
            border=ft.Border.all(1, ft.Colors.with_opacity(0.35, BORDER_SUBTLE)),
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=12, vertical=6),
        ))
        self.refresh()

    async def reset(self, e):
        await self.alarm.release()
        if self.mode == "down":
            self.down_end, self.down_left = None, 0.0
        else:
            self.up_start, self.up_saved = None, 0.0
            self.laps.clear()
            self.lap_list.controls.clear()
        self.refresh()
        if self.mode == "down":
            self.clock.value = "00:00"
            safe_update(self.clock)


# ───────────────────────── الموسيقى والفيديو ─────────────────────────
class MusicView(ft.Column):
    def __init__(self, app_page, data):
        super().__init__(spacing=10, expand=True, scroll=ft.ScrollMode.AUTO)
        self.app_page, self.store = app_page, data
        self.audio = None
        self.index = -1
        self.playing = False
        self.current_audio_src = None
        self.current_video_src = None
        self.background_mode = True  # تشغيل الصوت في الخلفية عند إطفاء الشاشة أو الخروج
        self.video_control = None
        self._audio_started = False
        self.split = False          # صوت وفيديو منفصلان
        self.ended = False
        self.in_background = False
        self.session = 0            # يتغير مع كل مقطع لإلغاء المهام القديمة
        self.lock = asyncio.Lock()  # يمنع تداخل الأوامر عند الضغط السريع

        self.url = ft.TextField(
            label="رابط يوتيوب أو رابط صوت/فيديو مباشر",
            dense=True,
            expand=True,
            rtl=False,
            bgcolor=ft.Colors.with_opacity(0.85, GLASS_CARD_ALT),
            border_color=ft.Colors.with_opacity(0.45, BORDER_GLASS),
            focused_border_color=WHITE,
            color=WHITE,
            label_style=ft.TextStyle(color=TEXT_SECONDARY, size=12),
            border_radius=14,
        )
        self.busy = ft.ProgressBar(visible=False, color=WHITE, bgcolor=BORDER_SUBTLE)
        self.now = ft.Text("لا يوجد تشغيل", size=13, color=WHITE,
                           weight=ft.FontWeight.W_600, max_lines=1,
                           overflow=ft.TextOverflow.ELLIPSIS)
        self.mode_badge = ft.Text(
            "تشغيل الخلفية مفعّل (صوت)",
            size=11,
            color=TEXT_SECONDARY,
        )
        self.play_btn = ft.IconButton(
            ft.Icons.PLAY_CIRCLE_FILLED,
            icon_size=46,
            icon_color=WHITE,
            on_click=self.toggle,
        )
        self.bg_switch = ft.Switch(
            label="تشغيل في الخلفية / عند إيقاف الشاشة",
            value=True,
            active_color=WHITE,
            active_track_color=TEXT_MUTED,
            on_change=self.toggle_bg_mode,
        )
        self.video_box = ft.Container(
            content=self._video_placeholder("شاشة عرض الفيديو — الصق رابطاً واضغط تشغيل"),
            visible=True,
            height=320,
            width=None,
            expand=True,
            border_radius=18,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            bgcolor="#000000",
            border=ft.Border.all(1, ft.Colors.with_opacity(0.55, BORDER_GLASS)),
            shadow=glass_shadow(blur=20, y=6, alpha=0.55),
            alignment=ft.Alignment.CENTER,
        )
        self.fallback = ft.TextButton(
            "فتح في تطبيق يوتيوب",
            visible=False,
            on_click=self.open_external,
            style=ft.ButtonStyle(color=WHITE),
        )
        self.playlist = ft.Column(spacing=6)

        input_card = glass_card(
            ft.Column([
                ft.Row([
                    self.url,
                    ft.Container(
                        ft.IconButton(
                            ft.Icons.PLAY_ARROW,
                            icon_color=BLACK,
                            on_click=self.play_url,
                        ),
                        bgcolor=WHITE,
                        border_radius=14,
                        shadow=glass_shadow(blur=12, y=3, alpha=0.35),
                        width=44,
                        height=44,
                        alignment=ft.Alignment.CENTER,
                    ),
                ], spacing=8),
                self.busy,
                self.fallback,
                self.bg_switch,
                ft.OutlinedButton(
                    "إضافة مقاطع من الهاتف",
                    icon=ft.Icons.LIBRARY_MUSIC,
                    on_click=self.add_files,
                    style=ft.ButtonStyle(
                        color=WHITE,
                        bgcolor=ft.Colors.with_opacity(0.6, GLASS_ELEVATED),
                        side=ft.BorderSide(1, ft.Colors.with_opacity(0.45, BORDER_GLASS)),
                        shape=ft.RoundedRectangleBorder(radius=14),
                    ),
                ),
            ], spacing=8),
            padding=14,
            radius=22,
        )

        player_card = glass_card(
            ft.Column([
                self.now,
                self.mode_badge,
                ft.Row([
                    ft.IconButton(ft.Icons.SKIP_PREVIOUS, icon_color=SILVER,
                                  rtl=False, on_click=lambda e: self.step(-1)),
                    self.play_btn,
                    ft.IconButton(ft.Icons.SKIP_NEXT, icon_color=SILVER,
                                  rtl=False, on_click=lambda e: self.step(1)),
                ], alignment=ft.MainAxisAlignment.CENTER, spacing=12),
            ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=2),
            padding=12,
            radius=22,
            alt=True,
        )

        self.controls = [input_card, self.video_box, player_card, self.playlist]
        self.build_list()

    def resize_video(self, width, height):
        available = (height or 840) - 430
        self.video_box.height = max(240, min(560, available))
        safe_update(self.video_box)

    def build_list(self):
        self.playlist.controls = [
            ft.Container(
                content=ft.ListTile(
                    leading=ft.Icon(
                        ft.Icons.GRAPHIC_EQ if i == self.index else ft.Icons.MUSIC_NOTE,
                        color=WHITE if i == self.index else TEXT_SECONDARY,
                        size=20,
                    ),
                    title=ft.Text(
                        t["name"],
                        max_lines=1,
                        size=13,
                        color=WHITE if i == self.index else SILVER,
                        weight=ft.FontWeight.W_600 if i == self.index else ft.FontWeight.NORMAL,
                    ),
                    on_click=(lambda e, i=i: None) if not t.get("enabled", True) else lambda e, i=i: self.app_page.run_task(self.play_index, i),
                    trailing=ft.Row([
                        ft.IconButton(
                            ft.Icons.VISIBILITY if t.get("enabled", True) else ft.Icons.VISIBILITY_OFF,
                            icon_color=TEXT_MUTED,
                            icon_size=18,
                            tooltip="إخفاء/إظهار في قائمة التشغيل",
                            on_click=lambda e, i=i: self.toggle_track(i),
                        ),
                        ft.IconButton(
                            ft.Icons.DELETE_OUTLINE,
                            icon_color=TEXT_MUTED,
                            icon_size=18,
                            on_click=lambda e, i=i: self.remove(i),
                        ),
                    ], spacing=0, tight=True),
                ),
                bgcolor=ft.Colors.with_opacity(0.88 if i == self.index else 0.72,
                                               GLASS_ELEVATED if i == self.index else GLASS_CARD),
                border_radius=16,
                border=ft.Border.all(
                    1.2 if i == self.index else 1,
                    WHITE if i == self.index else ft.Colors.with_opacity(0.4, BORDER_SUBTLE),
                ),
                shadow=glass_shadow(blur=16, y=5, alpha=0.45) if i == self.index else None,
                opacity=1.0 if t.get("enabled", True) else 0.48,
            ) for i, t in enumerate(self.store["tracks"])
        ]

    def toggle_track(self, i):
        track = self.store["tracks"][i]
        track["enabled"] = not track.get("enabled", True)
        save_data(self.store)
        self.build_list()
        safe_update(self)

    def toggle_bg_mode(self, e):
        self.background_mode = bool(e.control.value)
        if self.background_mode:
            self.mode_badge.value = "تشغيل الخلفية مفعّل (صوت + فيديو)"
        else:
            self.mode_badge.value = "سيتوقف الصوت عند إيقاف الشاشة"
        safe_update(self)

    def handle_app_lifecycle(self, state):
        """ما يحدث عند قفل الشاشة أو الخروج ثم العودة."""
        name = getattr(state, "name", str(state)).upper()
        if name in ("HIDE", "PAUSE", "DETACH"):
            self.in_background = True
            if not self.background_mode and self.playing:
                self.app_page.run_task(self.pause_all)
            elif self.split and self.video_control is not None:
                # الصوت يستمر، والصورة المكتومة تتوقف
                self.app_page.run_task(self.video_control.pause)
        elif name in ("RESUME", "SHOW"):
            self.in_background = False
            if self.split and self.playing:
                self.app_page.run_task(self.resume_all)

    def _video_placeholder(self, text):
        return ft.Column(
            [
                ft.Icon(ft.Icons.ONDEMAND_VIDEO, color=TEXT_MUTED, size=34),
                ft.Text(text, size=11, color=TEXT_MUTED, text_align=ft.TextAlign.CENTER),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
        )

    async def pause_all(self):
        for player in (self.audio, self.video_control):
            if player is not None:
                try:
                    await player.pause()
                except Exception as ex:
                    print("pause:", ex)
        self.set_playing(False)
        safe_update(self)

    async def resume_all(self):
        try:
            if self.ended:  # انتهى المقطع: نعيده من البداية
                if self.video_control is not None:
                    await self.video_control.seek(0)
                if self.audio is not None:
                    await self.audio.play()
                if self.video_control is not None:
                    await self.video_control.play()
                self.ended = False
            else:
                if self.split:  # نعيد الصورة إلى موضع الصوت قبل الاستئناف
                    position = await self.audio.get_current_position()
                    if position is not None:
                        await self.video_control.seek(position)
                if self.audio is not None:
                    await self.audio.resume()
                if self.video_control is not None:
                    await self.video_control.play()
            self.set_playing(True)
        except Exception as ex:
            print("resume:", ex)
        safe_update(self)

    async def release_players(self):
        """يوقف المقطع الحالي تماماً قبل بدء غيره."""
        audio, video = self.audio, self.video_control
        self.audio, self.video_control = None, None
        self.split = self.ended = self._audio_started = False
        for action in ([video.pause] if video else []) + ([audio.release] if audio else []):
            try:
                await asyncio.wait_for(action(), timeout=3)
            except Exception as ex:
                print("release:", ex)
        self.video_box.content = self._video_placeholder(
            "شاشة عرض الفيديو — الصق رابطاً واضغط تشغيل")
        safe_update(self.video_box)

    async def play_src(self, audio_src, name, video_src=None, headers=None):
        """
        1) فيديو فيه صوت: flet_video وحده.
        2) فيديو بلا صوت: flet_video مكتوم + flet_audio للصوت، مع مزامنة.
        3) ملف صوتي فقط: flet_audio.
        """
        self.session += 1
        session = self.session
        async with self.lock:
            if session != self.session:
                return
            await self.release_players()
            split = bool(video_src and audio_src and str(audio_src) != str(video_src))
            audio_ready, video_ready = asyncio.Event(), asyncio.Event()
            error = None
            youtube_url = "youtu" in (self.url.value or "").lower()
            youtu_prelude = youtube_url and bool(video_src)

            if video_src:
                self.video_control = fv.Video(
                    playlist=[fv.VideoMedia(video_src, http_headers=headers)],
                    autoplay=(not split and not youtu_prelude),
                    muted=split or youtu_prelude,
                    volume=0 if split else (0 if youtu_prelude else 100),
                    fit=ft.BoxFit.COVER,
                    expand=True,
                    # أزرار المشغل الداخلية تفصل الصوت عن الصورة، فنخفيها
                    **({"controls": None} if split else {}),
                    pause_upon_entering_background_mode=split or not self.background_mode,
                    on_load=lambda e: video_ready.set(),
                )
                self.video_box.content = self.video_control

            if split or not video_src:
                self.audio = fa.Audio(
                    src=audio_src,
                    release_mode=fa.ReleaseMode.STOP,
                    on_loaded=lambda e: audio_ready.set(),
                    on_state_change=self.state_changed,
                )
            safe_update(self.app_page)

            waits = []
            if video_src:
                waits.append(video_ready.wait())
            if self.audio is not None:
                waits.append(audio_ready.wait())
            try:
                await asyncio.wait_for(asyncio.gather(*waits), timeout=15)
            except asyncio.TimeoutError:
                print("load timeout: video", video_ready.is_set(), "audio", audio_ready.is_set())
            if session != self.session:
                return

            if youtu_prelude:
                try:
                    await asyncio.wait_for(self.video_control.play(), timeout=15)
                    await asyncio.sleep(5)
                    if session != self.session:
                        return
                    await self.video_control.seek(0)
                    self.video_control.muted = False
                    self.video_control.volume = 100
                    safe_update(self.video_control)
                    await self.video_control.play()
                except Exception as ex:
                    error = str(ex) or type(ex).__name__
                    print("youtube prelude failed:", repr(ex))

            if self.audio is not None and not youtu_prelude:
                try:
                    await asyncio.wait_for(self.audio.play(), timeout=15)
                    self._audio_started = True
                except Exception as ex:
                    error = str(ex) or type(ex).__name__
                    print("audio play failed:", repr(ex))
            elif split and youtu_prelude:
                try:
                    await asyncio.wait_for(self.audio.play(), timeout=15)
                    self._audio_started = True
                    await self.video_control.seek(0)
                    await self.video_control.play()
                except Exception as ex:
                    error = str(ex) or type(ex).__name__
                    print("split youtube play failed:", repr(ex))
            if split and not youtu_prelude:
                try:
                    await self.video_control.play()
                except Exception as ex:
                    error = str(ex)
                    print("video play failed:", repr(ex))

            self.split = split and self._audio_started
            self.set_playing(bool(video_src) or self._audio_started)
            self.now.value = name
            if split:
                self.mode_badge.value = ("صوت وفيديو منفصلان — متزامنان" if self.split
                                         else f"تعذر تشغيل مسار الصوت: {error}"[:120])
            elif video_src:
                self.mode_badge.value = "الصوت داخل الفيديو"
            else:
                self.mode_badge.value = ("ملف صوتي" if self._audio_started
                                         else f"تعذر التشغيل: {error}"[:120])
            self.fallback.visible = "youtu" in (self.url.value or "") and bool(video_src)
            self.build_list()
            safe_update(self)

        if video_src and session == self.session:
            self.app_page.run_task(self.sync_loop, session)

    async def sync_loop(self, session):
        """كل ثانية: يصحح الانحراف بين الصوت والصورة (الصوت هو المرجع)."""
        last_seek = 0.0
        while session == self.session and self.video_control is not None:
            await asyncio.sleep(1)
            if session != self.session or self.in_background:
                continue
            try:
                video = self.video_control
                if not self.split:  # قد يوقف المستخدم الفيديو من أزراره الداخلية
                    playing = await video.is_playing()
                    if playing != self.playing:
                        self.set_playing(playing)
                        safe_update(self.play_btn)
                    continue
                if not self.playing or await video.is_completed():
                    continue
                audio_pos = await self.audio.get_current_position()
                video_pos = await video.get_current_position()
                if audio_pos is None or video_pos is None:
                    continue
                drift = abs(audio_pos.in_milliseconds - video_pos.in_milliseconds)
                # مهلة بين التصحيحات حتى لا يعلق الفيديو في التحميل
                if drift > 700 and time.time() - last_seek > 4:
                    await video.seek(audio_pos)
                    last_seek = time.time()
                if not await video.is_playing():
                    await video.play()
            except Exception as ex:
                print("sync:", ex)

    async def add_files(self, e):
        files = await ft.FilePicker().pick_files(
            allow_multiple=True, file_type=ft.FilePickerFileType.AUDIO)
        for f in files or []:
            if f.path:
                self.store["tracks"].append(
                    {"name": f.name, "path": import_file(f, "music"), "enabled": True})
        save_data(self.store)
        self.build_list()
        safe_update(self)

    def remove(self, i):
        track = self.store["tracks"].pop(i)
        remove_stored_file(track["path"])
        if i == self.index:
            self.index = -1
            self.app_page.run_task(self.stop)
        elif i < self.index:
            self.index -= 1
        save_data(self.store)
        self.build_list()
        safe_update(self)

    async def stop(self):
        self.session += 1
        async with self.lock:
            await self.release_players()
        self.current_audio_src = self.current_video_src = None
        self.set_playing(False)
        self.now.value = "لا يوجد تشغيل"
        safe_update(self)

    def set_playing(self, value):
        self.playing = value
        self.play_btn.icon = ft.Icons.PAUSE_CIRCLE_FILLED if value else ft.Icons.PLAY_CIRCLE_FILLED

    async def play_index(self, i):
        self.index = i
        track = self.store["tracks"][i]
        await self.play_src(track["path"], track["name"])

    def step(self, direction):
        if self.store["tracks"]:
            i = (self.index + direction) % len(self.store["tracks"])
            self.app_page.run_task(self.play_index, i)

    async def toggle(self, e):
        if self.lock.locked():
            return
        if self.playing:
            await self.pause_all()
        elif self.audio is not None or self.video_control is not None:
            await self.resume_all()
        elif self.store["tracks"]:
            await self.play_index(0)

    async def state_changed(self, e):
        if e.control is not self.audio or e.state != fa.AudioState.COMPLETED:
            return
        self.ended = True
        self.set_playing(False)
        if self.video_control is not None:
            await self.video_control.pause()
        if self.index >= 0:
            self.step(1)
        else:
            safe_update(self)

    async def play_url(self, e):
        url = (self.url.value or "").strip()
        if not url.startswith(("http://", "https://")):
            self.app_page.show_dialog(ft.SnackBar(
                ft.Text("الصق رابطاً صحيحاً", color=BLACK),
                bgcolor=WHITE,
            ))
            return
        self.busy.visible, self.fallback.visible = True, False
        safe_update(self)
        try:
            name = url.rsplit("/", 1)[-1]
            audio_url, video_url, headers = url, None, None
            if "youtu" in url:
                clean_url = url.split("&list=", 1)[0].split("?list=", 1)[0]
                audio_url, video_url, name, headers = await asyncio.to_thread(
                    extract_media_streams, clean_url)
            elif url.lower().endswith((".mp4", ".webm", ".mov", ".m3u8")):
                video_url = url
            self.index = -1
            await self.play_src(audio_url, name, video_src=video_url, headers=headers)
        except Exception as ex:
            print("youtube:", ex)
            self.now.value = "تعذر جلب الوسائط من الرابط"
            self.fallback.visible = True
            self.mode_badge.value = f"{ex}"[:120]
        self.busy.visible = False
        safe_update(self)

    async def open_external(self, e):
        await ft.UrlLauncher().launch_url(
            self.url.value.strip(), mode=ft.LaunchMode.EXTERNAL_APPLICATION)


# ───────────────────── الصور التحفيزية ─────────────────────
class Stickers:
    """صور فوق البرنامج: اسحب للتحريك، تكبر بإصبعين أو عجلة الماوس، ضغطة مطولة للحذف."""

    def __init__(self, data, layer, page, on_change=None):
        self.store, self.layer = data, layer
        self.on_change = on_change
        self.base_count = len(layer.controls)
        self.locked = False
        self.page = page
        self.float_boxes = {}
        self.float_task_started = False
        self.selected_item = None
        self.render()

    def resize_item(self, item, amount):
        item["size"] = min(350, max(60, item["size"] + amount))
        box = next((b for b, stored in self.float_boxes.values() if stored is item), None)
        if box:
            box.content.content.width = item["size"]
            safe_update(box)
        save_data(self.store)

    def render(self):
        overlays = [c for c in self.layer.controls if getattr(c, "_stars_overlay", False)]
        del self.layer.controls[self.base_count:]
        self.float_boxes.clear()
        for item in self.store["images"]:
            self.layer.controls.append(self.make(item))
        for overlay in overlays:
            self.layer.controls.append(overlay)
        if not self.float_task_started:
            self.float_task_started = True
            self.page.run_task(self.float_loop)

    async def float_loop(self):
        phase = 0.0
        while True:
            await asyncio.sleep(1.2)
            if not self.locked:
                phase += 0.95
                for item_id, (box, item) in list(self.float_boxes.items()):
                    if getattr(box, "_dragging", False):
                        continue
                    offset = 3.5 * math.sin(phase + (item["x"] + item["y"]) * 0.015)
                    box.top = item["y"] + offset
                    safe_update(box)

    def make(self, item):
        image_view = ft.Image(
            src=item["path"],
            width=item["size"],
            fit=ft.BoxFit.CONTAIN,
            error_content=ft.Icon(ft.Icons.BROKEN_IMAGE, color=TEXT_MUTED),
        )
        image = ft.Container(
            content=image_view,
            border_radius=16,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            border=ft.Border.all(1, ft.Colors.with_opacity(0.45, BORDER_GLASS)),
            shadow=glass_shadow(blur=22, y=8, alpha=0.65),
        )
        if not item.get("visible", True):
            return ft.TransparentPointer(content=ft.Container(), left=item["x"], top=item["y"], visible=False)
        if self.locked:
            return ft.TransparentPointer(content=image, left=item["x"], top=item["y"])

        base = {}

        def start(e):
            base["size"] = item["size"]
            box._dragging = True
            box.scale = 1.08

        def move(e):
            max_x = (box.page.width or 400) - 50
            max_y = (box.page.height or 800) - 150
            delta_x = getattr(e.focal_point_delta, "x", 0) or 0
            delta_y = getattr(e.focal_point_delta, "y", 0) or 0
            item["x"] = min(max_x, max(-item["size"] / 2, item["x"] + delta_x))
            item["y"] = min(max_y, max(0, item["y"] + delta_y))
            if e.pointer_count > 1:
                item["size"] = min(350, max(60, base.get("size", item["size"]) * e.scale))
                image_view.width = item["size"]
            box.left, box.top = item["x"], item["y"]
            safe_update(box)

        def enter(e):
            self.selected_item = item
            box.scale = 1.08
            safe_update(box)

        def exit(e):
            if not getattr(box, "_dragging", False):
                box.scale = 1.0
                safe_update(box)

        def wheel_resize(e):
            delta = getattr(e.scroll_delta, "y", 0)
            if delta:
                self.resize_item(item, 10 if delta < 0 else -10)

        def delete(e):
            self.remove_at(self.store["images"].index(item))

        def scale_end(e):
            box._dragging = False
            box.scale = 1.0
            save_data(self.store)
            safe_update(box)

        box = ft.GestureDetector(
            content=image, left=item["x"], top=item["y"], drag_interval=16,
            scale=1.0,
            trackpad_scroll_causes_scale=True,
            on_enter=enter, on_exit=exit,
            on_scale_start=start, on_scale_update=move,
            on_scale_end=scale_end,
            on_scroll=wheel_resize,
            on_long_press=delete)
        self.float_boxes[item.get("id", id(item))] = (box, item)
        return box

    def remove_at(self, idx):
        if not (0 <= idx < len(self.store["images"])):
            return
        removed = self.store["images"].pop(idx)
        remove_stored_file(removed.get("path"))
        save_data(self.store)
        self.render()
        safe_update(self.layer)
        if self.on_change:
            self.on_change()

    async def add(self, e):
        files = await ft.FilePicker().pick_files(
            allow_multiple=True, file_type=ft.FilePickerFileType.IMAGE)
        added = False
        for n, f in enumerate(files or []):
            if f.path:
                self.store["images"].append({
                    "id": uuid.uuid4().hex[:8],
                    "name": f.name,
                    "path": import_file(f, "images"),
                    "x": 20 + 30 * n,
                    "y": 40 + 30 * n,
                    "size": 130,
                    "visible": True,
                })
                added = True
        if added:
            save_data(self.store)
            self.render()
            safe_update(self.layer)
            if self.on_change:
                self.on_change()

    def set_locked(self, e):
        self.locked = e.control.value
        self.render()
        safe_update(self.layer)


def main(page: ft.Page):
    page.title = "مدربي"
    page.rtl = True
    page.bgcolor = BG_COLOR
    page.theme_mode = ft.ThemeMode.DARK
    page.theme = ft.Theme(
        color_scheme=ft.ColorScheme(
            primary=WHITE,
            on_primary=BLACK,
            surface=GLASS_CARD,
            on_surface=WHITE,
            outline=BORDER_GLASS,
        )
    )
    page.padding = 0
    platform = getattr(page, "platform", None)
    is_mobile = bool(getattr(platform, "is_mobile", lambda: False)())
    if not is_mobile:
        page.window.width, page.window.height = 960, 900

    data = load_data()

    # ── طبقة الخلفية (صورة مخصصة + طبقة تعتيم رمادية/سوداء ناعمة) ──
    wallpaper_img = ft.Image(
        src=data["wallpaper"] or "",
        fit=ft.BoxFit.COVER,
        width=page.width or 960,
        height=page.height or 900,
        visible=bool(data["wallpaper"]),
        error_content=ft.Container(bgcolor=BG_COLOR),
    )
    wallpaper_scrim = ft.Container(
        bgcolor=ft.Colors.with_opacity(0.68 if data["wallpaper"] else 0.0, BG_COLOR),
        expand=True,
    )
    bg_layer = ft.Stack(
        [wallpaper_img, wallpaper_scrim],
        expand=True,
    )

    calendar_view = CalendarView(data)
    music_view = MusicView(page, data)
    music_view.resize_video(page.width or 960, page.height or 900)

    def handle_resize(e):
        width = page.width or 960
        height = page.height or 900
        wallpaper_img.width = width
        wallpaper_img.height = height
        music_view.resize_video(width, height)
        safe_update(wallpaper_img)

    page.on_resize = handle_resize

    home_timer_text = ft.Text(
        "00:00",
        size=15,
        weight=ft.FontWeight.BOLD,
        color=WHITE,
        rtl=False,
    )
    home_music_icon = ft.Icon(ft.Icons.PLAY_ARROW, color=BLACK, size=22)

    def toggle_home_music(e):
        page.run_task(music_view.toggle, e)

    home_music_button = ft.Container(
        ft.IconButton(
            icon=home_music_icon,
            on_click=toggle_home_music,
            icon_color=BLACK,
            width=46,
            height=46,
        ),
        bgcolor=WHITE,
        border_radius=999,
        border=ft.Border.all(1, ft.Colors.with_opacity(0.7, WHITE)),
        shadow=glass_shadow(blur=16, y=5, alpha=0.45),
    )

    def update_home_timer(value):
        home_timer_text.value = value
        safe_update(home_timer_text)

    timer = TimerPanel(page, on_tick=update_home_timer)
    timer.animate_offset = ft.Animation(1600, ft.AnimationCurve.EASE_IN_OUT)
    calendar_float = ft.Container(
        calendar_view,
        animate_offset=ft.Animation(1800, ft.AnimationCurve.EASE_IN_OUT),
    )

    home_bottom_row = ft.Row(
        [
            ft.Container(
                ft.Row(
                    [
                        ft.Icon(ft.Icons.TIMER_OUTLINED, color=TEXT_SECONDARY, size=18),
                        home_timer_text,
                    ],
                    spacing=7,
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                bgcolor=ft.Colors.with_opacity(0.78, GLASS_CARD),
                border=ft.Border.all(1, ft.Colors.with_opacity(0.55, BORDER_GLASS)),
                border_radius=999,
                padding=ft.Padding.symmetric(horizontal=14, vertical=8),
            ),
            home_music_button,
        ],
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=10,
    )

    home_view = ft.Stack(
        [
            ft.Container(expand=True),
            ft.Container(
                home_bottom_row,
                left=0,
                right=0,
                bottom=12,
            ),
        ],
        expand=True,
    )

    original_music_set_playing = music_view.set_playing

    def set_home_music_state(value):
        original_music_set_playing(value)
        home_music_icon.icon = ft.Icons.PAUSE if value else ft.Icons.PLAY_ARROW
        safe_update(home_music_icon)

    music_view.set_playing = set_home_music_state

    # ربط دورة حياة التطبيق للتحكم بالتشغيل في الخلفية وعند قفل الشاشة
    page.on_app_lifecycle_state_change = lambda e: music_view.handle_app_lifecycle(e.state)

    pages_stack = ft.Stack(expand=True)
    top = ft.Container(pages_stack, expand=True)
    timer.visible = True
    main_column = ft.Column([top, timer], spacing=12)
    base = ft.Container(main_column, padding=14, left=0, top=0, right=0, bottom=0)
    layer = ft.Stack([bg_layer, base], expand=True)

    # ── قسم التحفيز + إدارة الخلفية + إزالة صورة معينة ──
    gallery_column = ft.Column(spacing=8)
    wallpaper_status = ft.Text(
        "الخلفية الحالية: صورة مخصصة" if data["wallpaper"] else "الخلفية الحالية: داكنة افتراضية",
        size=12,
        color=TEXT_SECONDARY,
    )

    def refresh_motivation_lists(*, update_bg=True):
        wallpaper_has_img = bool(data.get("wallpaper"))
        wallpaper_img.src = data["wallpaper"] or ""
        wallpaper_img.visible = wallpaper_has_img
        wallpaper_scrim.bgcolor = ft.Colors.with_opacity(0.68 if wallpaper_has_img else 0.0, BG_COLOR)
        if update_bg:
            safe_update(bg_layer)

        wallpaper_status.value = (
            "الخلفية الحالية: صورة مخصصة"
            if wallpaper_has_img
            else "الخلفية الحالية: داكنة افتراضية"
        )
        clear_wallpaper_btn.disabled = not wallpaper_has_img

        rows = []
        if not data["images"]:
            rows.append(ft.Text("لا توجد صور تحفيزية مضافة بعد.", size=12, color=TEXT_MUTED))
        else:
            for idx, item in enumerate(data["images"]):
                label = item.get("name") or Path(item.get("path", "")).name or f"صورة {idx + 1}"
                rows.append(
                    ft.Container(
                        content=ft.Row([
                            ft.Container(
                                ft.Image(src=item["path"], fit=ft.BoxFit.COVER),
                                width=44,
                                height=44,
                                border_radius=10,
                                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                                border=ft.Border.all(1, ft.Colors.with_opacity(0.45, BORDER_GLASS)),
                            ),
                            ft.Text(
                                label,
                                size=12,
                                color=SILVER,
                                expand=True,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.IconButton(
                                ft.Icons.VISIBILITY if item.get("visible", True) else ft.Icons.VISIBILITY_OFF,
                                icon_color=WHITE,
                                tooltip="إخفاء/إظهار الصورة",
                                on_click=lambda e, i=idx: toggle_image_visibility(i),
                            ),
                            ft.IconButton(
                                ft.Icons.DELETE_OUTLINE,
                                icon_color=WHITE,
                                tooltip="إزالة الصورة",
                                on_click=lambda e, i=idx: stickers.remove_at(i),
                            ),
                        ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                        bgcolor=ft.Colors.with_opacity(0.8, GLASS_CARD_ALT),
                        border_radius=14,
                        border=ft.Border.all(1, ft.Colors.with_opacity(0.35, BORDER_SUBTLE)),
                        padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                    )
                )
        gallery_column.controls = rows
        safe_update(motivation_view)

    def toggle_image_visibility(idx):
        if not (0 <= idx < len(data["images"])):
            return
        item = data["images"][idx]
        item["visible"] = not item.get("visible", True)
        save_data(data)
        stickers.render()
        refresh_motivation_lists(update_bg=False)

    stickers = Stickers(data, layer, page, on_change=refresh_motivation_lists)

    async def pick_wallpaper(e):
        files = await ft.FilePicker().pick_files(
            allow_multiple=False, file_type=ft.FilePickerFileType.IMAGE)
        if files and files[0].path:
            old_wp = data.get("wallpaper")
            data["wallpaper"] = import_file(files[0], "wallpaper")
            remove_stored_file(old_wp)
            save_data(data)
            refresh_motivation_lists(update_bg=True)

    def clear_wallpaper(e):
        old_wp = data.get("wallpaper")
        data["wallpaper"] = None
        remove_stored_file(old_wp)
        save_data(data)
        refresh_motivation_lists(update_bg=True)

    clear_wallpaper_btn = ft.OutlinedButton(
        "إزالة الخلفية",
        icon=ft.Icons.HIDE_IMAGE,
        disabled=not bool(data.get("wallpaper")),
        on_click=clear_wallpaper,
        style=ft.ButtonStyle(
            color=WHITE,
            bgcolor=ft.Colors.with_opacity(0.6, GLASS_ELEVATED),
            side=ft.BorderSide(1, ft.Colors.with_opacity(0.45, BORDER_GLASS)),
            shape=ft.RoundedRectangleBorder(radius=14),
        ),
    )

    motivation_view = ft.Column([
        glass_card(
            ft.Column([
                ft.Text("خلفية التطبيق", size=17, weight=ft.FontWeight.W_700, color=WHITE),
                wallpaper_status,
                ft.Row([
                    ft.FilledButton(
                        "تعيين صورة كخلفية",
                        icon=ft.Icons.WALLPAPER,
                        on_click=pick_wallpaper,
                        style=ft.ButtonStyle(
                            bgcolor=WHITE,
                            color=BLACK,
                            shape=ft.RoundedRectangleBorder(radius=14),
                        ),
                    ),
                    clear_wallpaper_btn,
                ], spacing=8, wrap=True),
            ], spacing=10),
            padding=16,
            radius=22,
        ),
        glass_card(
            ft.Column([
                ft.Text("صور التحفيز", size=17, weight=ft.FontWeight.W_700, color=WHITE),
                ft.Text("أضف صوراً عائمة فوق التطبيق أو احذف صورة محددة",
                        size=12, color=TEXT_SECONDARY),
                ft.FilledButton(
                    "إضافة صورة",
                    icon=ft.Icons.ADD_PHOTO_ALTERNATE,
                    on_click=stickers.add,
                    style=ft.ButtonStyle(
                        bgcolor=WHITE,
                        color=BLACK,
                        shape=ft.RoundedRectangleBorder(radius=14),
                        padding=ft.Padding.symmetric(horizontal=20, vertical=11),
                    ),
                ),
                ft.Switch(
                    label="قفل الصور في مكانها",
                    active_color=WHITE,
                    active_track_color=TEXT_MUTED,
                    on_change=stickers.set_locked,
                ),
                gallery_column,
            ], spacing=10),
            padding=16,
            radius=22,
            alt=True,
        ),
        glass_card(
            ft.Column([
                ft.Text("طريقة الاستخدام", size=14, weight=ft.FontWeight.W_600, color=WHITE),
                ft.Text(
                    "• اسحب الصورة لتحريكها أينما تريد\n"
                    "• كبّرها أو صغّرها بإصبعين\n"
                    "• اضغط مطولاً أو استخدم زر الحذف لإزالة صورة معينة",
                    size=12,
                    color=TEXT_SECONDARY,
                ),
            ], spacing=6),
            padding=14,
            radius=20,
        ),
    ], spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)

    refresh_motivation_lists(update_bg=False)

    # نجوم متساقطة في الهوم وفوق الصور العائمة على طبقة التطبيق.
    star_controls = []
    for i in range(18):
        star = ft.Container(
            content=ft.Icon(
                ft.Icons.STAR_ROUNDED,
                color=ft.Colors.with_opacity(random.uniform(0.45, 0.95), WHITE),
                size=random.randint(10, 19),
            ),
            width=22,
            height=22,
            alignment=ft.Alignment.CENTER,
        )
        star_controls.append(ft.TransparentPointer(
            content=star,
            left=random.uniform(10, 350),
            top=random.uniform(-80, 780),
        ))

    stars_layer = ft.Stack(star_controls, expand=True)
    stars_wrapper = ft.TransparentPointer(content=stars_layer)
    stars_wrapper._stars_overlay = True
    layer.controls.append(stars_wrapper)
    stars_running = {"value": True}

    def toggle_stars(e):
        stars_running["value"] = not stars_running["value"]
        e.control.content = "إظهار النجوم" if not stars_running["value"] else "إخفاء النجوم"
        e.control.icon = ft.Icons.VISIBILITY if not stars_running["value"] else ft.Icons.VISIBILITY_OFF
        stars_wrapper.visible = stars_running["value"] and getattr(page.navigation_bar, "selected_index", 0) == 0
        safe_update(e.control)
        safe_update(stars_wrapper)

    stars_toggle = ft.FilledButton(
        "إخفاء النجوم",
        icon=ft.Icons.VISIBILITY_OFF,
        on_click=toggle_stars,
        style=ft.ButtonStyle(
            bgcolor=ft.Colors.with_opacity(0.88, GLASS_CARD),
            color=WHITE,
            side=ft.BorderSide(1, ft.Colors.with_opacity(0.7, BORDER_GLASS)),
            shape=ft.RoundedRectangleBorder(radius=999),
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
        ),
    )
    settings_title = ft.Text("الإعدادات", size=20, weight=ft.FontWeight.BOLD, color=WHITE)
    stars_title = ft.Text("النجوم", size=17, weight=ft.FontWeight.W_700, color=WHITE)
    stars_description = ft.Text("تتحكم في ظهور النجوم في الصفحة الرئيسية", size=12, color=TEXT_SECONDARY)
    language_title = ft.Text("اللغة", size=17, weight=ft.FontWeight.W_700, color=WHITE)
    language_description = ft.Text("تبديل واجهة التطبيق بين العربية والإنجليزية", size=12, color=TEXT_SECONDARY)
    language_state = {"code": data.get("language", "ar")}
    language_button = ft.FilledButton(
        "English",
        icon=ft.Icons.TRANSLATE,
        style=ft.ButtonStyle(
            bgcolor=ft.Colors.with_opacity(0.88, GLASS_CARD),
            color=WHITE,
            side=ft.BorderSide(1, ft.Colors.with_opacity(0.7, BORDER_GLASS)),
            shape=ft.RoundedRectangleBorder(radius=999),
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
        ),
    )

    def set_language_ui(code):
        is_ar = code == "ar"
        settings_title.value = "الإعدادات" if is_ar else "Settings"
        stars_title.value = "النجوم" if is_ar else "Stars"
        stars_description.value = "تتحكم في ظهور النجوم في الصفحة الرئيسية" if is_ar else "Control stars shown on the home page"
        language_title.value = "اللغة" if is_ar else "Language"
        language_description.value = "تبديل واجهة التطبيق بين العربية والإنجليزية" if is_ar else "Switch the app interface between Arabic and English"
        language_button.text = "English" if is_ar else "العربية"
        stars_toggle.text = "إخفاء النجوم" if is_ar and stars_running["value"] else ("إظهار النجوم" if is_ar else ("Hide Stars" if stars_running["value"] else "Show Stars"))
        page.rtl = is_ar
        navbar = getattr(page, "navigation_bar", None)
        if navbar is not None:
            navbar.destinations = [
                ft.NavigationBarDestination(icon=ft.Icons.HOME_OUTLINED, selected_icon=ft.Icons.HOME,
                                            label="الرئيسية" if is_ar else "Home"),
                ft.NavigationBarDestination(icon=ft.Icons.CALENDAR_MONTH_OUTLINED, selected_icon=ft.Icons.CALENDAR_MONTH,
                                            label="التقويم" if is_ar else "Calendar"),
                ft.NavigationBarDestination(icon=ft.Icons.MUSIC_NOTE_OUTLINED, selected_icon=ft.Icons.MUSIC_NOTE,
                                            label="الموسيقى" if is_ar else "Music"),
                ft.NavigationBarDestination(icon=ft.Icons.SETTINGS_OUTLINED, selected_icon=ft.Icons.SETTINGS,
                                            label="الإعدادات" if is_ar else "Settings"),
            ]
        developer_title.value = "معلومات المطور" if is_ar else "Developer Information"
        developer_description.value = "التواصل مع مطور التطبيق" if is_ar else "Contact the app developer"
        developer_button.text = "عرض المعلومات" if is_ar else "View Details"
        safe_update(settings_title)
        safe_update(stars_title)
        safe_update(stars_description)
        safe_update(language_title)
        safe_update(language_description)
        safe_update(language_button)
        safe_update(stars_toggle)
        if navbar is not None:
            safe_update(navbar)
        safe_update(developer_title)
        safe_update(developer_description)
        safe_update(developer_button)
        safe_update(page)

    def toggle_language(e):
        language_state["code"] = "en" if language_state["code"] == "ar" else "ar"
        data["language"] = language_state["code"]
        save_data(data)
        set_language_ui(language_state["code"])

    language_button.on_click = toggle_language

    async def open_external_url(url):
        await ft.UrlLauncher().launch_url(url, mode=ft.LaunchMode.EXTERNAL_APPLICATION)

    async def open_developer_info(e):
        is_ar = language_state["code"] == "ar"
        dialog = ft.AlertDialog(
            title=ft.Text("معلومات المطور" if is_ar else "Developer Information"),
            content=ft.Column([
                ft.Text("نصرالدين بن هجيرة" if is_ar else "Nasreddine Ben Hdjira"),
                ft.Text("0796285122"),
                ft.Text("Telegram: https://t.me/DINMANDO"),
            ], tight=True, spacing=8),
            actions=[
                ft.TextButton("اتصال", on_click=lambda _: page.run_task(open_external_url, "tel:+213796285122")),
                ft.TextButton("تيليغرام", on_click=lambda _: page.run_task(open_external_url, "https://t.me/DINMANDO")),
                ft.TextButton("إغلاق" if is_ar else "Close", on_click=lambda _: page.pop_dialog()),
            ],
        )
        page.show_dialog(dialog)

    developer_title = ft.Text("معلومات المطور", size=17, weight=ft.FontWeight.W_700, color=WHITE)
    developer_description = ft.Text("التواصل مع مطور التطبيق", size=12, color=TEXT_SECONDARY)
    developer_button = ft.FilledButton(
        "عرض المعلومات",
        icon=ft.Icons.PERSON,
        on_click=open_developer_info,
        style=ft.ButtonStyle(
            bgcolor=ft.Colors.with_opacity(0.88, GLASS_CARD),
            color=WHITE,
            side=ft.BorderSide(1, ft.Colors.with_opacity(0.7, BORDER_GLASS)),
            shape=ft.RoundedRectangleBorder(radius=999),
            padding=ft.Padding.symmetric(horizontal=12, vertical=8),
        ),
    )

    motivation_view.controls.insert(0, settings_title)
    motivation_view.controls.insert(
        1,
        glass_card(
            ft.Column([
                stars_title,
                stars_description,
                stars_toggle,
            ], spacing=8),
            padding=16,
            radius=22,
        ),
    )
   
    motivation_view.controls.insert(
        5,
        glass_card(
            ft.Column([
                developer_title,
                developer_description,
                developer_button,
            ], spacing=8),
            padding=16,
            radius=22,
        ),
    )

    async def falling_stars_loop():
        speeds = [random.uniform(1.2, 3.2) for _ in star_controls]
        drifts = [random.uniform(-0.35, 0.35) for _ in star_controls]
        while True:
            await asyncio.sleep(0.035)
            if not stars_running["value"] or getattr(page.navigation_bar, "selected_index", 0) != 0:
                continue
            page_height = page.height or 840
            page_width = page.width or 410
            for i, star in enumerate(star_controls):
                star.top = (star.top or 0) + speeds[i]
                star.left = (star.left or 0) + drifts[i]
                if star.top > page_height:
                    star.top = random.uniform(-120, -20)
                    star.left = random.uniform(10, max(20, page_width - 30))
                elif star.left < 0 or star.left > page_width:
                    star.left = random.uniform(10, max(20, page_width - 30))
                safe_update(star)

    page.run_task(falling_stars_loop)

    views = [home_view, calendar_float, music_view, motivation_view]

    async def float_calendar_and_timer_loop():
        phase = 0.0
        while True:
            await asyncio.sleep(0.12)
            phase += 0.035
            lift = math.sin(phase) * 0.1
            calendar_float.offset = ft.Offset(0, lift)
            timer.offset = ft.Offset(0, lift * 0.6)
            safe_update(calendar_float)
            safe_update(timer)

    page.run_task(float_calendar_and_timer_loop)

    # الصفحة غير المختارة تُزاح خارج الشاشة بدل حذفها، فيبقى الفيديو يعمل
    pages_stack.controls = [
        ft.Container(view, left=0, top=0, right=0, bottom=0,
                     offset=ft.Offset(0 if i == 0 else 3, 0),
                     opacity=1 if i == 0 else 0,
                     animate_offset=ft.Animation(320, ft.AnimationCurve.EASE_OUT_CUBIC),
                     animate_opacity=ft.Animation(220, ft.AnimationCurve.EASE_IN_OUT))
        for i, view in enumerate(views)
    ]

    def navigate(e):
        for i, holder in enumerate(pages_stack.controls):
            holder.offset = ft.Offset(0 if i == e.control.selected_index else 3, 0)
            holder.opacity = 1 if i == e.control.selected_index else 0
        stars_wrapper.visible = e.control.selected_index == 0 and stars_running["value"]
        timer.visible = e.control.selected_index == 0
        safe_update(pages_stack)
        safe_update(stars_wrapper)
        safe_update(timer)

    page.navigation_bar = ft.NavigationBar(
        bgcolor=ft.Colors.with_opacity(0.92, NAV_GLASS),
        indicator_color=GLASS_ELEVATED,
        on_change=navigate,
        destinations=[
            ft.NavigationBarDestination(
                icon=ft.Icons.HOME_OUTLINED,
                selected_icon=ft.Icons.HOME,
                label="الرئيسية",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.CALENDAR_MONTH_OUTLINED,
                selected_icon=ft.Icons.CALENDAR_MONTH,
                label="التقويم",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.MUSIC_NOTE_OUTLINED,
                selected_icon=ft.Icons.MUSIC_NOTE,
                label="الموسيقى",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.SETTINGS_OUTLINED,
                selected_icon=ft.Icons.SETTINGS,
                label="الإعدادات",
            ),
        ],
    )
    set_language_ui(language_state["code"])

    if not is_mobile:
        try:
            page.window.title_bar_hidden = True
            page.window.title_bar_buttons_hidden = True
            page.window.update()
        except Exception:
            pass

    def minimize_window(e):
        page.window.minimized = True
        page.window.update()

    def toggle_maximize_window(e):
        page.window.maximized = not page.window.maximized
        page.window.update()

    def close_window(e):
        page.run_task(page.window.close)

    def start_window_drag(e):
        page.run_task(page.window.start_dragging)

    app_title_bar = ft.Container(
        ft.GestureDetector(
            content=ft.Row([
                ft.Text("مدربي", size=14, weight=ft.FontWeight.BOLD, color=WHITE),
                ft.Row([
                    ft.IconButton(ft.Icons.REMOVE,
    icon_size=18,
    icon_color="#BFBFBF",
    tooltip="تصغير",
    on_click=minimize_window,
    width=36,
    height=36,),
                    ft.IconButton(ft.Icons.CROP_SQUARE,icon_size=18, icon_color=SILVER, tooltip="تكبير النافذة", on_click=toggle_maximize_window),
                    ft.IconButton(
    ft.Icons.CLOSE,
    icon_size=18,
    icon_color="#FFFFFF",
    hover_color=ft.Colors.with_opacity(0.20, "#FF0000"),
    tooltip="إغلاق",
    on_click=close_window,
),
                ], spacing=2),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
            on_pan_start=start_window_drag,
        ),
        bgcolor=ft.Colors.TRANSPARENT,
        opacity=1,
        height=30,
        padding=ft.Padding.symmetric(horizontal=10),
        border=None,
        shadow=None,
        left=0,
        right=0,
        top=0,
    )

    stack_controls = [ft.SafeArea(layer, expand=True)]
    if not is_mobile:
        stack_controls.append(app_title_bar)
    page.add(ft.Stack(stack_controls, expand=True))


if __name__ == "__main__":
    ft.run(main)
