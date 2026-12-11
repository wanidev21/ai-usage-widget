"""AI 사용량 위젯 — 화면 위에 항상 떠 있는 작은 사용량 표시 창.

실행: 이 파일을 더블클릭하거나 `pythonw ai_usage_widget.pyw`
조작: 드래그로 이동 · 섹션 제목 클릭으로 접기/펼치기 · 우클릭 메뉴
"""
import base64
import collections
import ctypes
import json
import os
import queue
import statistics
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback

import fullscreen
import providers
from alerts import AlertTracker, show_toast
from providers import ProviderError, bridge

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
STATE_PATH = os.path.join(HERE, "state.json")
LOG_PATH = os.path.join(HERE, "widget.log")
STARTUP_PATH = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup",
                            "AI Usage Widget.vbs")
SHORTCUT_PATH = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs",
                             "AI 사용량 위젯.lnk")

DEFAULT_CONFIG = {
    "opacity": 0.92,
    "alerts": {"enabled": True, "thresholds": [80, 90]},
    "providers": [
        {"type": "claude", "enabled": True, "interval": 60, "plan_interval": 180},
        {"type": "grok_web", "enabled": True, "port": 47321},
        {"type": "gemini_web", "enabled": True},
        {"type": "chatgpt_web", "enabled": True},
        {"type": "anthropic_api", "enabled": False, "interval": 600, "admin_key": "", "monthly_budget_usd": 0},
        {"type": "openai_api", "enabled": False, "interval": 600, "admin_key": "", "monthly_budget_usd": 0},
        {"type": "xai_api", "enabled": False, "interval": 600, "management_key": "", "team_id": "",
         "timezone": "Asia/Seoul"},
        {"type": "antigravity", "enabled": True},
    ],
}

BG, FG, MUTED, ACCENT, TRACK = "#1e2128", "#e8eaed", "#9aa0a6", "#d97757", "#3a3f4a"
GREEN, AMBER, RED = "#4caf7a", "#e0a030", "#e05252"
FONT = ("Malgun Gothic", 9)
FONT_BOLD = ("Malgun Gothic", 9, "bold")
FONT_SMALL = ("Malgun Gothic", 8)
# 작업표시줄 위 두 줄 요약. 글자 위아래 여백을 없애(bd=0, pady=0) 10pt 두 줄이 60px 작업표시줄에 들어간다(실측 50px)
FONT_DOCK = ("Malgun Gothic", 10)
FONT_DOCK_BOLD = ("Malgun Gothic", 10, "bold")
BAR_W, BAR_H = 150, 6
DOCK_COLLAPSE_SECS = 10  # 작업표시줄에서 펼친 창은 마우스가 이만큼 벗어나 있으면 다시 접는다
DOCK_TICK_MS = 1000      # 작업표시줄 모드 감시 간격
DOCK_TICK_FAST_MS = 250  # 작업표시줄이 자동 숨김일 때 — 작업표시줄이 올라오면 바로 같이 보이도록
SAMPLE_SECS = 3          # 작업표시줄 색을 다시 읽는 간격 (배경화면·테마가 바뀌어도 따라가게)
LOG_MAX_BYTES = 1024 * 1024


def load_json(path, default):
    try:
        with open(path, encoding="utf-8-sig") as f:  # 메모장이 붙이는 BOM 허용
            return json.load(f)
    except (OSError, ValueError):
        return default


def load_config():
    """config.json. 파일이 없거나 JSON 형식이 깨졌으면 기본값 (원인은 widget.log에)."""
    cfg = load_json(CONFIG_PATH, None)
    if not isinstance(cfg, dict):
        if os.path.exists(CONFIG_PATH):
            log("config.json을 읽지 못해 기본 설정으로 실행함 (JSON 형식 확인)")
        return DEFAULT_CONFIG
    return cfg


def provider_entries(cfg):
    """config의 providers 중 dict이고 type이 문자열인 항목. 손으로 고치다 형식이 틀려도 위젯·메뉴가 죽지 않게."""
    items = cfg.get("providers") if isinstance(cfg, dict) else None
    if not isinstance(items, list):
        return []
    return [p for p in items if isinstance(p, dict) and isinstance(p.get("type"), str)]


def save_json(path, data):
    """임시 파일에 다 쓴 뒤 바꿔치기한다. 쓰는 도중 꺼져도 state.json이 반쪽짜리로 남아
    창 위치·알림 기록이 통째로 사라지지 않게. 실패해도(백신이 잠깐 잠근 경우 등) 위젯은 계속 돈다."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError:
        log_exception()
        return False


def log(text):
    try:
        if os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:  # 오류가 반복돼도 로그가 끝없이 커지지 않게
            os.replace(LOG_PATH, LOG_PATH + ".1")
    except OSError:
        pass
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + text + "\n")
    except OSError:
        pass


def log_exception():
    log(traceback.format_exc())


STALE_SUMMARY_SECS = 30 * 60  # 최소화 요약에서 이보다 오래된 값은 흐리게 표시 (최신 값처럼 보이지 않게)

# 작업표시줄에 붙인 요약의 색. 밝은 작업표시줄 위에 어두운 상자가 떠 있으면 어색해서 Windows 테마를 따른다.
DARK = {"bg": BG, "fg": FG, "muted": MUTED, "border": "#2e323b", "bars": (GREEN, AMBER, RED)}
LIGHT = {"bg": "#f3f3f3", "fg": "#1b1b1b", "muted": "#5f6368", "border": "#d0d0d0",
         "bars": ("#1f8a4c", "#a8650a", "#c62828")}


def bar_color(pct, palette=DARK):
    green, amber, red = palette["bars"]
    return green if pct < 70 else amber if pct < 90 else red


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def _rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


# 작업표시줄 위 숫자(%) 색. 눈에 띄게 채도가 높은 색에서 시작해, 배경과 대비가 모자라면 그만큼만 어둡게/밝게 한다.
VIVID_ON_LIGHT = ("#00a046", "#e07800", "#e0201b")
VIVID_ON_DARK = ("#3ee07a", "#ffb321", "#ff5c5c")
MIN_CONTRAST = 3.5  # 작고 굵은 숫자가 작업표시줄 위에서 또렷이 읽히는 정도


def _luminance(rgb):
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _mix(a, b, t):
    """a에서 b 쪽으로 t(0~1)만큼 섞은 색."""
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def readable(color, bg, toward):
    """color를 bg 위에서 MIN_CONTRAST 이상이 될 때까지 toward(검정/흰색) 쪽으로 조금씩 옮긴다."""
    for step in range(21):
        c = _mix(color, toward, step / 20)
        if contrast(c, bg) >= MIN_CONTRAST:
            return c
    return toward


def palette_from_rgb(rgb):
    """작업표시줄에서 읽은 색을 배경으로 쓰는 팔레트. 글자만 작업표시줄 위에 떠 있는 것처럼 보이게 한다.
    글자색은 배경 밝기로 고른다. AI 이름(label)은 글자색에 가깝게 또렷하게, 오래된 값(muted)은 배경 쪽으로 흐리게,
    숫자(%)는 선명한 초록·주황·빨강을 배경 대비가 충분하도록 맞춰 쓴다."""
    rgb = tuple(rgb)
    light = contrast((0, 0, 0), rgb) >= contrast((255, 255, 255), rgb)  # 검정 글자가 더 잘 보이는 배경
    base = LIGHT if light else DARK
    fg = _rgb(base["fg"])
    toward = (0, 0, 0) if light else (255, 255, 255)
    label = _mix(fg, rgb, 0.2)
    muted = _mix(fg, rgb, 0.45)
    bars = tuple(_hex(readable(_rgb(c), rgb, toward)) for c in (VIVID_ON_LIGHT if light else VIVID_ON_DARK))
    return {"bg": _hex(rgb), "fg": base["fg"], "label": _hex(label), "muted": _hex(muted),
            "border": _hex(rgb), "bars": bars}


def sample_taskbar_rgb(bar, win):
    """작업표시줄 bar(left, top, right, bottom)에서 위젯 창 win(x, y, w, h) 좌우 ±80px를 읽어
    채널별 중앙값을 돌려준다(아이콘·다른 위젯 픽셀이 조금 섞여도 흔들리지 않게). 못 읽으면 None.
    맨 위 1px 테두리를 피해 위아래 가장자리 근처 두 줄을 읽고, 위젯 자신이 걸친 부분은 뺀다."""
    left, top, right, bottom = bar
    x0, x1 = max(left, win[0] - 80), min(right, win[0] + win[2] + 80)
    pixels = []
    for y in (top + 3, bottom - 4):
        row = fullscreen.grab_row(x0, y, x1 - x0)
        if win[1] <= y < win[1] + win[3]:
            row = [p for i, p in enumerate(row) if not win[0] <= x0 + i < win[0] + win[2]]
        pixels += row
    if len(pixels) < 20:
        return None
    return tuple(int(statistics.median(c)) for c in zip(*pixels))


Dock = collections.namedtuple("Dock", "x y hidden auto_hide bar mon")


def dock_geometry(right, point, w, h, mini):
    """작업표시줄 모드에서 w×h 창의 위치. right는 창 오른쪽 끝(None이면 시계 왼쪽), point는 모니터를 고르는 점.

    - 접힘: 가로 작업표시줄 안 세로 가운데. 자동 숨김 작업표시줄이 내려가 있으면 hidden=True(같이 숨는다).
    - 펼침: 작업표시줄 바로 위(작업표시줄이 위에 있으면 바로 아래).
    - 세로 작업표시줄이나 창보다 얇은 작업표시줄: 들어갈 자리가 없어 작업 영역 아래쪽에 붙인다.
    """
    mon, work = fullscreen.monitor_rects(*point)
    _, bar = fullscreen.taskbar(mon)
    if right is None:
        tray = fullscreen.tray_left(mon)
        right = tray - 8 if tray is not None else mon.right - 200
        if bar is not None:  # 처음 자리: 작업표시줄에 올라간 다른 프로그램 창(PC 모니터 위젯 등)과 겹치면 그 왼쪽으로
            others, start = fullscreen.taskbar_occupants(bar), right
            for _ in range(len(others)):
                hit = [o for o in others if o[0] < right and o[2] > right - w]
                if not hit:
                    break
                right = min(o[0] for o in hit) - 8
            if right - w < max(bar[0], mon.left):  # 왼쪽에 빈자리가 없으면 원래 자리(겹치면 사용자가 끌어 옮김)
                right = start
    x = max(mon.left, min(right - w, mon.right - w))
    # 작업 영역이 모니터 전체 = 작업표시줄이 자리를 차지하지 않음 = 자동 숨김 (또는 작업표시줄 없음)
    auto_hide = (work.left, work.top, work.right, work.bottom) == (mon.left, mon.top, mon.right, mon.bottom)
    horizontal = bar is not None and bar[2] - bar[0] > bar[3] - bar[1]
    bottom_of_work = work.top if work.top > mon.top else work.bottom - h
    if mini:
        if horizontal and h <= bar[3] - bar[1]:
            return Dock(x, bar[1] + (bar[3] - bar[1] - h) // 2, False, auto_hide, bar, mon)
        if bar is None and auto_hide:
            return Dock(x, None, True, auto_hide, bar, mon)
        return Dock(x, bottom_of_work, False, auto_hide, bar, mon)
    if horizontal:
        return Dock(x, bar[3] if bar[1] <= mon.top else bar[1] - h, False, auto_hide, bar, mon)
    return Dock(x, bottom_of_work, False, auto_hide, bar, mon)


def pythonw_path():
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pythonw if os.path.exists(pythonw) else sys.executable


def ensure_start_menu_shortcut():
    """시작 메뉴에 바로가기를 만든다(없을 때만). 실수로 종료해도 Windows 키 → "AI 사용량"으로 바로 다시 켤 수 있게.
    .lnk는 COM으로만 만들 수 있어 PowerShell을 창 없이 부른다. 경로는 작은따옴표를 두 번 써서 이스케이프한다."""
    if os.path.exists(SHORTCUT_PATH) or not os.path.isdir(os.path.dirname(SHORTCUT_PATH)):
        return

    def q(s):
        return "'" + s.replace("'", "''") + "'"
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({q(SHORTCUT_PATH)})\n"
              f"$s.TargetPath = {q(pythonw_path())}\n"
              f"$s.Arguments = {q(chr(34) + os.path.abspath(__file__) + chr(34))}\n"
              f"$s.WorkingDirectory = {q(HERE)}\n"
              f"$s.Description = 'AI 사용량 위젯'\n"
              "$s.Save()\n")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                          "-EncodedCommand", base64.b64encode(script.encode("utf-16-le")).decode("ascii")],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        log_exception()


def taskbar_is_light():
    """Windows 설정 → 개인 설정 → 색 → "기본 Windows 모드"가 밝게인지 (작업표시줄 색을 정함)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False


def ago(ts):
    s = int(time.time() - ts)
    if s < 60:
        return "방금"
    return f"{s // 60}분 전" if s < 3600 else f"{s // 3600}시간 전" if s < 86400 else f"{s // 86400}일 전"


class Worker(threading.Thread):
    def __init__(self, idx, provider, interval, out):
        super().__init__(daemon=True)
        self.idx, self.provider, self.interval, self.out = idx, provider, interval, out
        self.wake = threading.Event()
        self.alive = True

    def run(self):
        while self.alive:
            # 조회 전에 지운다. 조회 중에 bridge가 깨우면 그 신호가 남아 있어 바로 한 번 더 조회한다
            # (wait 뒤에 지우면 그 사이에 온 신호를 잃어 한 주기를 늦게 반영한다).
            self.wake.clear()
            rows, err = None, None
            try:
                rows = self.provider.fetch()
            except ProviderError as e:
                err = str(e)
            except Exception as e:  # noqa: BLE001 — 위젯은 계속 살아 있어야 함
                log_exception()
                err = f"오류: {e}"
            if self.alive:
                self.out.put((self.idx, self.provider.title, rows, err, self.provider.updated_at or time.time()))
            self.wake.wait(self.interval)


class Section:
    def __init__(self, parent, key, title, collapsed, on_toggle):
        self.key, self.collapsed, self.on_toggle = key, collapsed, on_toggle
        self.rows, self.err, self.updated = None, None, None
        self._rendered = None
        self.frame = tk.Frame(parent, bg=BG)
        self.frame.pack(fill="x", pady=(8, 0))
        head = tk.Frame(self.frame, bg=BG)
        head.pack(fill="x")
        self.title = tk.Label(head, text=title, font=FONT_BOLD, fg=ACCENT, bg=BG, anchor="w")
        self.title.pack(side="left")
        self.status = tk.Label(head, text="불러오는 중…", font=FONT_SMALL, fg=MUTED, bg=BG)
        self.status.pack(side="right")
        for w in (head, self.title, self.status):
            w.bind("<ButtonRelease-1>", self._toggle)
        self.body = tk.Frame(self.frame, bg=BG)
        self.body.columnconfigure(1, weight=1)
        if not collapsed:
            self.body.pack(fill="x")

    def _toggle(self, event):
        if not self.on_toggle(self.key, event):
            return
        self.collapsed = not self.collapsed
        if self.collapsed:
            self.body.pack_forget()
        else:
            self.body.pack(fill="x")
        self.refresh_status()

    def update(self, title, rows, err, ts):
        self.title.config(text=title)
        self.err = err
        if rows is not None:
            self.rows, self.updated = rows, ts
        self._render()
        self.refresh_status()

    def refresh_status(self):
        if self.collapsed and self.rows:
            first = next((r for r in self.rows if r.value), None)
            text = f"{first.label} {first.value}" if first else ""
        elif self.updated:
            text = ago(self.updated) + (" · 갱신 실패" if self.err else "")
        else:
            text = "" if self.err else "불러오는 중…"
        self.status.config(text=text, fg=AMBER if self.err and self.collapsed else MUTED)

    def _render(self):
        if self._rendered == (self.rows, self.err):  # 내용이 그대로면 다시 그리지 않아 깜빡임을 막는다
            return
        self._rendered = (self.rows, self.err)
        for w in self.body.winfo_children():
            w.destroy()
        r = 0
        for row in self.rows or []:
            if row.label or row.value:
                tk.Label(self.body, text=row.label, font=FONT, fg=MUTED, bg=BG, anchor="w").grid(
                    row=r, column=0, sticky="w")
                tk.Label(self.body, text=row.value, font=FONT, fg=FG, bg=BG, anchor="e").grid(
                    row=r, column=1, columnspan=2, sticky="e", padx=(12, 0))
                r += 1
            if row.percent is not None or row.note:
                line = tk.Frame(self.body, bg=BG)
                line.grid(row=r, column=0, columnspan=3, sticky="we", pady=(1, 3))
                if row.percent is not None:
                    pct = max(0.0, min(100.0, float(row.percent)))
                    bar = tk.Canvas(line, width=BAR_W, height=BAR_H, bg=TRACK, highlightthickness=0)
                    bar.create_rectangle(0, 0, BAR_W * pct / 100, BAR_H, fill=bar_color(pct), width=0)
                    bar.pack(side="left", pady=2)
                if row.note:
                    tk.Label(line, text=row.note, font=FONT_SMALL, fg=MUTED, bg=BG).pack(side="right")
                r += 1
        if self.err:
            tk.Label(self.body, text="⚠ " + self.err, font=FONT_SMALL, fg=AMBER, bg=BG, anchor="w",
                     wraplength=260, justify="left").grid(row=r, column=0, columnspan=3, sticky="w")


def resolve_color(token, pal):
    """요약 글자의 색 토큰 → 실제 색. 창마다 팔레트(작업표시줄 색)가 달라서 색은 그릴 때 정한다."""
    if token == "fg":
        return pal["fg"]
    if token == "label":  # AI 이름. 작업표시줄 위에서는 또렷하게, 펼친 창·떠 있는 요약에서는 예전처럼 흐리게
        return pal.get("label", pal["muted"])
    if isinstance(token, tuple):  # ("pct", 사용률)
        return bar_color(token[1], pal)
    return pal["muted"]  # "muted", "stale"


class SummaryView:
    """최소화 요약을 그린다. 본 창과 다른 모니터의 작업표시줄 창이 같이 쓴다.
    값만 바뀌었으면 그 글자만 고친다(지우고 다시 만들면 갱신 때마다 깜빡인다)."""

    def __init__(self, frame, bind_click):
        self.frame, self.bind_click = frame, bind_click
        self.key, self.labels, self.flat = None, [], []

    def render(self, parts, docked, pal):
        """parts: 항목마다 [(글자, 굵게, 색 토큰, 왼쪽 여백)]. 다시 만들었으면 True(크기가 바뀌었을 수 있음)."""
        flat = [(text, resolve_color(token, pal)) for item in parts for text, _, token, _ in item]
        key = (docked, pal, [[(p[1], p[3]) for p in item] for item in parts])
        if key == self.key:
            for label, now, before in zip(self.labels, flat, self.flat):
                if now != before:
                    label.config(text=now[0], fg=now[1])
            self.flat = flat
            return False

        font, bold = (FONT_DOCK, FONT_DOCK_BOLD) if docked else (FONT, FONT_BOLD)
        tight = {"bd": 0, "pady": 0} if docked else {}
        for c in range(self.frame.grid_size()[0]):  # 지난 배치의 칸 최소 폭을 지운다
            self.frame.grid_columnconfigure(c, minsize=0)
        for w in self.frame.winfo_children():
            w.destroy()
        self.frame.configure(bg=pal["bg"])
        self.key, self.flat, self.labels = key, flat, []
        if docked:
            self._render_grid(parts, font, bold, pal, tight)
            return True
        for item in parts:
            for text, is_bold, token, gap in item:
                label = tk.Label(self.frame, text=text, font=bold if is_bold else font,
                                 fg=resolve_color(token, pal), bg=pal["bg"])
                label.pack(side="left", padx=(gap, 4 if text == "·" else 0))
                self.bind_click(label)
                self.labels.append(label)
        return True

    def _render_grid(self, parts, font, bold, pal, tight):
        """작업표시줄 위에서는 폭을 줄이려고 시계처럼 두 줄로 쌓는다. 위아래 두 항목이 칸을 같이 써서
        이름은 왼쪽, 숫자는 오른쪽 끝이 맞는다. 숫자 칸은 최소 "100%" 폭이라 자릿수가 바뀌어도 흔들리지 않는다."""
        col = 0
        for first in range(0, len(parts), 2):
            pair = parts[first:first + 2]
            for r, item in enumerate(pair):
                for j, (text, is_bold, token, gap) in enumerate(item):
                    f = bold if is_bold else font
                    number = token not in ("label", "muted")
                    pad = gap + (10 if first and j == 0 else 0)
                    label = tk.Label(self.frame, text=text, font=f, fg=resolve_color(token, pal),
                                     bg=pal["bg"], **tight)
                    label.grid(row=r, column=col + j, sticky="e" if number else "w", padx=(pad, 0))
                    if number:
                        width = pad + tkfont.Font(font=f).measure("100%")
                        if width > int(self.frame.grid_columnconfigure(col + j, "minsize")):
                            self.frame.grid_columnconfigure(col + j, minsize=width)
                    self.bind_click(label)
                    self.labels.append(label)
            col += max(len(item) for item in pair)


class DockMirror:
    """다른 모니터의 작업표시줄에 띄우는 요약 복제 창. 클릭하면 본 창을 이 모니터의 작업표시줄 위에서 펼친다.
    위치(오른쪽 끝)는 state["mirrors"][모니터 키]에 저장하고, 그 모니터 작업표시줄을 따라 가로로만 끈다."""

    def __init__(self, widget, key, mon):
        self.widget, self.key = widget, key
        self.mon = (mon.left, mon.top, mon.right, mon.bottom)
        self.win = tk.Toplevel(widget.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=BG, highlightthickness=0)
        self.frame = tk.Frame(self.win, bg=BG, cursor="hand2")
        self.frame.pack(padx=10, pady=2)
        self.view = SummaryView(self.frame, lambda w: widget._click(w, lambda: widget.expand_from(self)))
        widget._click(self.frame, lambda: widget.expand_from(self))
        self.pal = widget.fallback_palette()
        self.parts = None
        self.bar = None
        self.bar_hidden = self.hidden = False
        self.sampled_at = 0.0
        self.win.geometry(f"+{mon.left + 10}+{mon.bottom - 40}")
        self.win.update_idletasks()
        self.hwnd = fullscreen.toplevel(self.win.winfo_id())

    def point(self):
        return self.mon[0] + 10, self.mon[1] + 10

    def right(self):
        return self.win.winfo_x() + self.win.winfo_width()

    def render(self, parts):
        self.parts = parts
        if self.view.render(parts, True, self.pal):
            self.place()

    def place(self, right=None):
        """right를 주면(끌기) 그 자리로 옮기고 저장한다."""
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        saved = self.widget.state.setdefault("mirrors", {})
        g = dock_geometry(saved.get(self.key) if right is None else right, self.point(), w, h, True)
        self.bar, self.bar_hidden = g.bar, g.hidden
        if g.hidden:
            return
        if right is not None or self.key not in saved:
            saved[self.key] = g.x + w
        if (g.x, g.y) != (self.win.winfo_x(), self.win.winfo_y()):
            self.win.geometry(f"+{g.x}+{g.y}")

    def tick(self, fs_hide, dragging):
        if not dragging:
            self.place()
        should_hide = fs_hide or self.bar_hidden
        if should_hide != self.hidden:
            (fullscreen.hide if should_hide else fullscreen.show)(self.hwnd)
            self.hidden = should_hide
        if self.hidden:
            return
        if fullscreen.below_taskbar(self.hwnd):
            fullscreen.keep_topmost(self.hwnd)
        now = time.monotonic()
        if self.bar and now - self.sampled_at >= SAMPLE_SECS:
            self.sampled_at = now
            rgb = sample_taskbar_rgb(self.bar, (self.win.winfo_x(), self.win.winfo_y(),
                                                self.win.winfo_width(), self.win.winfo_height()))
            if rgb and palette_from_rgb(rgb) != self.pal:
                self.pal = palette_from_rgb(rgb)
                self.win.configure(bg=self.pal["bg"])
                if self.parts is not None:
                    self.render(self.parts)

    def destroy(self):
        self.win.destroy()


class Widget:
    def __init__(self):
        self.state = load_json(STATE_PATH, {})
        if not isinstance(self.state, dict):  # 손으로 고치다 형식이 깨진 경우
            self.state = {}
        self.queue = queue.Queue()
        self.workers, self.sections = [], []
        self.drag = None
        self._save_job = None

        self.root = tk.Tk()
        self.root.title("AI 사용량")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG, highlightthickness=1, highlightbackground="#2e323b")

        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=10, pady=(6, 0))
        self.top = top
        self.title_label = tk.Label(top, text="AI 사용량", font=FONT_BOLD, fg=FG, bg=BG)
        self.title_label.pack(side="left")
        self.summary = tk.Frame(top, bg=BG, cursor="hand2")  # 최소화 때만 보임
        self._click(self.summary, self.toggle_mini)
        self.summary_view = SummaryView(self.summary, lambda w: self._click(w, self.toggle_mini))
        self.buttons = {}
        for name, text, cmd in (("quit", "✕", self.quit), ("mini", "—", self.toggle_mini),
                                ("alpha", "◐", self.toggle_opacity), ("refresh", "⟳", self.refresh_all)):
            btn = tk.Label(top, text=text, font=FONT, fg=MUTED, bg=BG, cursor="hand2", padx=4)
            btn.pack(side="right")
            self._click(btn, cmd)
            self.buttons[name] = btn
        self.content = tk.Frame(self.root, bg=BG)
        self.content.pack(fill="both", padx=10, pady=(0, 8))

        self.root.bind_all("<ButtonPress-1>", self._drag_start)
        self.root.bind_all("<B1-Motion>", self._drag_move)
        self.root.bind_all("<ButtonRelease-1>", self._drag_end)  # "all" 태그라 클릭 처리(위젯별 바인딩) 뒤에 불린다
        self.root.bind_all("<Button-3>", self._menu)
        self.root.bind_all("<MouseWheel>", self._wheel)

        cfg = load_config()
        self.opacity = tk.DoubleVar(value=self.state.get("opacity", cfg.get("opacity", 0.92)))
        self.root.attributes("-alpha", self.opacity.get())
        self.startup = tk.BooleanVar(value=os.path.exists(STARTUP_PATH))
        self.alerts_on = tk.BooleanVar()
        self.auto_hide = tk.BooleanVar(value=self.state.get("auto_hide", True))
        self.dock = tk.BooleanVar(value=self.state.get("dock", True))  # 기본: 작게 내리면 작업표시줄에 붙는다
        self.dock_away_since = None  # 펼친 창에서 마우스가 벗어난 시각
        self.dock_had_focus = False  # 펼친 뒤 위젯이 포커스를 받은 적이 있는지 (다른 창을 누르면 접기 위해)
        self.bar_hidden = False      # 자동 숨김 작업표시줄이 내려가 있어 위젯도 숨겨야 함
        self.fs_hidden = False       # 전체화면 창이 있어 숨겨야 함
        self.hidden = False          # 실제로 숨겨 둔 상태
        self.bar_auto_hide = False   # 위젯이 있는 모니터의 작업표시줄이 자동 숨김인지 (감시 간격을 줄임)
        self.menu_open = False
        self.dock_all = tk.BooleanVar(value=self.state.get("dock_all", True))  # 다른 모니터 작업표시줄에도 표시
        self.mirrors = {}            # 모니터 키 → DockMirror
        self.expand_anchor = None    # 복제 창을 눌러 펼쳤으면 (오른쪽 끝, 모니터 점, 모니터 키)
        self.dock_bar = None         # 본 창이 붙은 작업표시줄의 보이는 부분
        self.dock_pal = None         # 본 창 작업표시줄에서 읽은 색의 팔레트
        self.sampled_at = 0.0
        self._applied = None
        self.light_bar = taskbar_is_light()
        self.mini = False
        self.hwnd = None
        self.load()
        if self.state.get("mini") or self.dock.get():
            self.toggle_mini()
        self._place()
        self.root.update_idletasks()
        self.hwnd = fullscreen.toplevel(self.root.winfo_id())
        self.fs_watcher = fullscreen.FullscreenWatcher(self.hwnd)
        self.root.after(1000, self._watch_fullscreen)
        self.root.after(DOCK_TICK_MS, self._watch_dock)
        self.root.after(300, self._poll)
        self.root.after(30000, self._tick)

    # ---- 설정 / 프로바이더 ----
    def _on_bridge_data(self, name):
        """bridge 수신 스레드에서 불린다. tk는 건드리지 않고 해당 워커만 깨운다."""
        for w in list(self.workers):
            if w.provider.bridge_name == name:
                w.wake.set()

    def load(self):
        if not os.path.exists(CONFIG_PATH):
            save_json(CONFIG_PATH, DEFAULT_CONFIG)
        cfg = load_config()
        alert_cfg = cfg.get("alerts", DEFAULT_CONFIG["alerts"])
        self.alerts_on.set(self.state.get("alerts_on", alert_cfg.get("enabled", True)))
        self.alerts = AlertTracker(self.state.setdefault("alerted", {}), alert_cfg.get("thresholds", [80, 90]))

        for w in self.workers:
            w.alive = False
            w.wake.set()
        for child in self.content.winfo_children():  # 섹션과 "켜세요" 안내까지 모두 지운다
            child.destroy()
        self.workers, self.sections = [], []
        self.queue = queue.Queue()

        providers.discover()
        bridge.on_receive = self._on_bridge_data
        for fname, err in providers.LOAD_ERRORS:
            log(f"플러그인 {fname} 로드 실패\n{err}")

        collapsed = set(self.state.get("collapsed", []))
        entries = provider_entries(cfg)
        # 섹션 키는 providers 목록 전체 안의 순번이다. 켜진 것만 세면 하나를 끌 때 뒤쪽 키가 밀려
        # 접힘·알림 기록이 다른 섹션에 붙는다.
        for i, opts in enumerate(entries):
            if not opts.get("enabled", True):
                continue
            cls = providers.REGISTRY.get(opts.get("type"))
            if cls is None:
                log(f"알 수 없는 프로바이더 type: {opts.get('type')!r} (config.json 확인)")
                continue
            try:
                provider = cls(opts)
            except Exception:  # noqa: BLE001
                log_exception()
                continue
            key = f"{opts['type']}:{i}"
            section = Section(self.content, key, provider.title, key in collapsed, self._can_toggle)
            section.short = provider.short or provider.title
            self.sections.append(section)
            worker = Worker(len(self.workers), provider, max(30, opts.get("interval", cls.interval)), self.queue)
            self.workers.append(worker)
            worker.start()
        if not self.sections:
            tk.Label(self.content, text="우클릭 → 표시할 AI에서 볼 항목을 켜세요", font=FONT_SMALL,
                     fg=MUTED, bg=BG).pack(pady=8)
        self._update_summary()  # 끈 AI의 값이 접힌 요약에 남지 않게 바로 다시 그린다

    def _provider_menu(self, parent):
        """config.json의 providers 항목마다 체크 메뉴를 만든다. 고르면 enabled를 바꿔 저장하고 다시 불러온다."""
        m = tk.Menu(parent, tearoff=0)
        entries = provider_entries(load_json(CONFIG_PATH, None))
        if not entries:
            m.add_command(label="config.json을 읽지 못함 (설정 열기로 확인)", state="disabled")
            return m, []
        seen, keep = {}, []
        for j, opts in enumerate(entries):
            typ = opts.get("type")
            cls = providers.REGISTRY.get(typ)
            label = cls.title if cls else f"{typ} (알 수 없는 type)"
            seen[label] = seen.get(label, 0) + 1
            if seen[label] > 1:
                label += f" ({seen[label]})"
            var = tk.BooleanVar(value=bool(opts.get("enabled", True)))
            keep.append(var)  # 메뉴가 떠 있는 동안 변수가 사라지지 않게
            m.add_checkbutton(label=label, variable=var, state="normal" if cls else "disabled",
                              command=lambda j=j, typ=typ, var=var: self._set_provider_enabled(j, typ, var.get()))
        return m, keep

    def _set_provider_enabled(self, j, typ, on):
        cfg = load_json(CONFIG_PATH, None)
        if not isinstance(cfg, dict):  # 깨진 파일을 기본값으로 덮어써 키를 날리지 않게
            log("config.json을 읽지 못해 표시할 AI를 바꾸지 않음 (JSON 형식 확인)")
            return
        entries = provider_entries(cfg)
        if not 0 <= j < len(entries) or entries[j]["type"] != typ:  # 메뉴를 연 사이 파일이 바뀜
            log("config.json이 바뀌어 표시할 AI를 바꾸지 않음 (메뉴를 다시 열어 주세요)")
            return
        entries[j]["enabled"] = bool(on)
        if save_json(CONFIG_PATH, cfg):
            self.load()

    def _can_toggle(self, key, event):
        if self.drag and self.drag[2]:
            return False
        collapsed = set(self.state.get("collapsed", []))
        collapsed.symmetric_difference_update({key})
        self.state["collapsed"] = sorted(collapsed)
        save_json(STATE_PATH, self.state)
        return True

    def _poll(self):
        # 여기서 예외가 나면 다음 예약이 빠져 화면 갱신이 영영 멈추므로, 예약은 finally에서 한다
        try:
            changed = False
            while True:
                try:
                    idx, title, rows, err, ts = self.queue.get_nowait()
                except queue.Empty:
                    break
                if 0 <= idx < len(self.sections):
                    try:
                        self.sections[idx].update(title, rows, err, ts)
                        changed = True
                        if rows is not None:
                            self._check_alerts(self.sections[idx], title, rows)
                    except Exception:  # noqa: BLE001 — 한 섹션의 이상한 값이 나머지를 막지 않게
                        log_exception()
            if changed:
                self._update_summary()
                self._keep_on_screen()
        except Exception:  # noqa: BLE001
            log_exception()
        finally:
            self.root.after(500, self._poll)

    def _check_alerts(self, section, title, rows):
        before = dict(self.alerts.alerted)
        fired = self.alerts.check(section.key, title, rows)  # 꺼져 있어도 상태는 따라가 켤 때 몰림 방지
        if self.alerts.alerted != before:  # 리셋으로 풀린 것도 저장해야 재시작 뒤 다음 알림이 빠지지 않는다
            save_json(STATE_PATH, self.state)
        if self.alerts_on.get():
            for head, body in fired:
                try:
                    show_toast(head, body)
                except OSError:
                    log_exception()

    def _apply_visibility(self):
        """전체화면·작업표시줄 숨김 중 하나라도 해당하면 숨기고, 둘 다 풀리면 포커스 없이 다시 보인다."""
        should_hide = self.fs_hidden or self.bar_hidden
        if self.hwnd and should_hide != self.hidden:
            (fullscreen.hide if should_hide else fullscreen.show)(self.hwnd)
            self.hidden = should_hide

    def _watch_fullscreen(self):
        try:
            self.fs_watcher.ours = {self.hwnd, *(m.hwnd for m in self.mirrors.values())}
            self.fs_hidden = bool(self.auto_hide.get() and self.fs_watcher.check())
            self._apply_visibility()
        except Exception:  # noqa: BLE001 — 감시 루프가 멈추지 않게
            log_exception()
        self.root.after(1000, self._watch_fullscreen)

    def _watch_dock(self):
        delay = DOCK_TICK_MS
        try:
            dragging = self.drag[3] if self.drag and self.drag[2] else None
            if not self.dock.get():
                self.bar_hidden = False
            elif not self.fs_hidden:
                if dragging is not self.root:
                    self._place_docked()  # 작업표시줄 크기·자동 숨김·해상도가 바뀌어도 따라간다
                if self.bar_auto_hide:
                    delay = DOCK_TICK_FAST_MS
                # 작업표시줄을 누르면 작업표시줄이 위젯 위로 올라온다. 그때만 다시 올린다
                # (매번 올리면 다른 앱의 메뉴·툴팁 같은 맨 위 창을 가린다).
                if not self.hidden and fullscreen.below_taskbar(self.hwnd):
                    fullscreen.keep_topmost(self.hwnd)
                if self.mini and not self.hidden:
                    self._sample_dock_color()
                if not self.mini:
                    self._dock_maybe_collapse()
            self._apply_visibility()
            self._sync_mirrors()
            for m in self.mirrors.values():
                m.tick(self.auto_hide.get() and self.fs_watcher.covers(m.hwnd), dragging is m.win)
                if m.bar is None and m.bar_hidden:
                    delay = DOCK_TICK_FAST_MS
        except Exception:  # noqa: BLE001 — 감시 루프가 멈추지 않게
            log_exception()
        self.root.after(delay, self._watch_dock)

    def _sample_dock_color(self):
        """본 창이 붙은 작업표시줄의 실제 색을 읽어 요약 배경으로 쓴다 (글자만 떠 있는 것처럼)."""
        now = time.monotonic()
        if not self.dock_bar or now - self.sampled_at < SAMPLE_SECS:
            return
        self.sampled_at = now
        r = self.root
        rgb = sample_taskbar_rgb(self.dock_bar, (r.winfo_x(), r.winfo_y(), r.winfo_width(), r.winfo_height()))
        if rgb and palette_from_rgb(rgb) != self.dock_pal:
            self.dock_pal = palette_from_rgb(rgb)
            self._update_summary()

    def fallback_palette(self):
        """작업표시줄 색을 아직 못 읽었을 때 (Windows 테마의 밝게/어둡게로 대신)."""
        return palette_from_rgb(_rgb((LIGHT if self.light_bar else DARK)["bg"]))

    def _home_monitor_key(self):
        right, y = self.state.get("dock_right"), self.state.get("dock_y")
        if right is None or y is None:
            return None
        return fullscreen.rect_key(fullscreen.monitor_rects(right - 10, y)[0])

    def _sync_mirrors(self):
        """작업표시줄 모드에서 본 창이 없는 모니터마다 작업표시줄이 있으면 복제 창을 하나씩 둔다.
        모니터를 빼거나 설정을 끄면 지운다."""
        want = {}
        if self.dock.get() and self.dock_all.get():
            home = self._home_monitor_key()
            for mon, _ in fullscreen.monitors():
                key = fullscreen.rect_key(mon)
                if key != home and fullscreen.taskbar(mon)[0]:
                    want[key] = mon
        for key in [k for k in self.mirrors if k not in want]:
            self.mirrors.pop(key).destroy()
            if self.expand_anchor and self.expand_anchor[2] == key:
                self.expand_anchor = None
        for key, mon in want.items():
            if key not in self.mirrors:
                mirror = self.mirrors[key] = DockMirror(self, key, mon)
                mirror.render(self._summary_parts(True))

    def expand_from(self, mirror):
        """복제 창을 누르면 본 창을 그 모니터의 작업표시줄 위에서 펼친다. 다시 누르면 접는다."""
        if not self.mini and self.expand_anchor and self.expand_anchor[2] == mirror.key:
            self.toggle_mini()
            return
        self.expand_anchor = (mirror.right(), mirror.point(), mirror.key)
        if self.mini:
            self.toggle_mini()
        else:
            self._place_docked()

    def _dock_maybe_collapse(self):
        """펼친 창은 다른 창을 누르거나(포커스가 떠남) 마우스가 한동안 벗어나 있으면 다시 접는다."""
        if self.menu_open:
            return
        inside = self._pointer_inside()
        # 복제 창을 눌러 펼친 경우 포커스는 복제 창에 있으므로 위젯의 창 전부를 "내 창"으로 본다
        focused = fullscreen.foreground() in {self.hwnd, *(m.hwnd for m in self.mirrors.values())}
        self.dock_had_focus = self.dock_had_focus or focused
        now = time.monotonic()
        if self.dock_had_focus and not focused:  # Alt+Tab처럼 마우스가 창 위에 있어도 포커스가 떠나면 접는다
            self.toggle_mini()
            return
        if inside:
            self.dock_away_since = None
            return
        if self.dock_away_since is None:
            self.dock_away_since = now
        if now - self.dock_away_since >= DOCK_COLLAPSE_SECS:
            self.toggle_mini()

    def _pointer_inside(self):
        px, py = self.root.winfo_pointerxy()
        x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
        return x <= px < x + self.root.winfo_width() and y <= py < y + self.root.winfo_height()

    def _toggle_dock(self):
        self.state["dock"] = self.dock.get()
        if self.dock.get():
            area = fullscreen.work_area(self.root.winfo_x() + 20, self.root.winfo_y() + 10)
            self.state["dock_y"] = area.top + 10  # 지금 있는 모니터의 작업표시줄에 붙인다
            self.state.pop("dock_right", None)
            if not self.mini:
                self.toggle_mini()
        else:
            self.bar_hidden = False
            self._apply_visibility()
        self._sync_buttons()
        self._update_summary()
        self._place()
        save_json(STATE_PATH, self.state)

    def _toggle_dock_all(self):
        self.state["dock_all"] = self.dock_all.get()
        self._sync_mirrors()
        save_json(STATE_PATH, self.state)

    def _toggle_auto_hide(self):
        self.state["auto_hide"] = self.auto_hide.get()
        save_json(STATE_PATH, self.state)

    def _toggle_alerts(self):
        self.state["alerts_on"] = self.alerts_on.get()
        save_json(STATE_PATH, self.state)

    # ---- 최소화 / 투명도 ----
    def _click(self, widget, cmd):
        widget.bind("<ButtonRelease-1>", lambda e: cmd() if not (self.drag and self.drag[2]) else None)

    def _dock_mini(self):
        return self.dock.get() and self.mini

    def _palette(self):
        """작업표시줄에 붙어 접혀 있을 때는 작업표시줄에서 읽은 색(못 읽었으면 Windows 테마)을 쓴다.
        펼친 창은 늘 어두운 색."""
        if self._dock_mini():
            return self.dock_pal or self.fallback_palette()
        return DARK

    def _apply_palette(self):
        """창 배경·테두리·투명도를 모드에 맞춘다. 작업표시줄 위에서는 테두리를 없애고 불투명하게 해서
        배경이 작업표시줄과 똑같아 글자만 보이게 한다(반투명이면 글자까지 흐려진다)."""
        pal, dock_mini = self._palette(), self._dock_mini()
        if (pal, dock_mini) == self._applied:
            return
        self._applied = (pal, dock_mini)
        self.root.configure(bg=pal["bg"], highlightthickness=0 if dock_mini else 1,
                            highlightbackground=pal["border"])
        for w in (self.top, self.summary, self.title_label, *self.buttons.values()):
            w.configure(bg=pal["bg"])
        self.root.attributes("-alpha", 1.0 if dock_mini else self.opacity.get())

    def _summary_parts(self, docked):
        """최소화 요약 내용. 항목마다 [(글자, 굵게, 색 토큰, 왼쪽 여백)] — 색은 창마다 팔레트로 정한다."""
        now = time.time()
        items = []
        for s in self.sections:
            row = next((r for r in s.rows or [] if r.percent is not None), None)
            extras = [r for r in s.rows or [] if r.mini and r.value and r is not row]
            if row:
                # 오래됐거나 마지막 갱신이 실패한 값은 흐리게 — 접힌 요약만 보고 최신 값으로 착각하지 않게
                stale = s.err or not s.updated or now - s.updated > STALE_SUMMARY_SECS
                items.append((s.short, row.value, row.percent, extras, stale))
        parts = []
        for i, (name, value, pct, extras, stale) in enumerate(items or [("AI 사용량", "", None, [], False)]):
            def token(p):
                return "stale" if stale else ("pct", float(p)) if p is not None else "fg"
            item = [("·", False, "muted", 4)] if i and not docked else []
            item += [(name, False, "label", 0), (value, True, token(pct), 3)]
            for extra in extras:
                if isinstance(extra.mini, str):
                    item.append((extra.mini, False, "label", 4))
                item.append((extra.value, False, token(extra.percent), 3))
            parts.append(item)
        return parts

    def _update_summary(self):
        self._apply_palette()
        docked = self._dock_mini()
        self.summary_view.render(self._summary_parts(docked), docked, self._palette())
        if self.mirrors:
            parts = self._summary_parts(True)
            for m in self.mirrors.values():
                m.render(parts)

    def toggle_mini(self):
        self.mini = not self.mini
        if self.mini:
            self.expand_anchor = None  # 다음 펼침은 본 창 자리에서
            self.content.pack_forget()
            self.title_label.pack_forget()
            self.summary.pack(side="left")
            self.top.pack_configure(pady=6)
            self.buttons["mini"].config(text="□")
            self._update_summary()
        else:
            self.summary.pack_forget()
            self.title_label.pack(side="left")
            self.top.pack_configure(pady=(6, 0))
            self.content.pack(fill="both", padx=10, pady=(0, 8))
            self.buttons["mini"].config(text="—")
            self._apply_palette()
        self.dock_away_since, self.dock_had_focus = None, False
        self._sync_buttons()
        self.state["mini"] = self.mini
        save_json(STATE_PATH, self.state)
        self._keep_on_screen()

    def _sync_buttons(self):
        """작업표시줄 위 한 줄에서는 폭을 줄이려고 버튼을 숨긴다(같은 기능이 우클릭 메뉴에 있음).
        작업표시줄에서 펼친 창에는 ✕를 두지 않는다 — 창을 닫으려다 위젯이 통째로 꺼지는 실수가 잦아서.
        이때 창 닫기는 —(접기)이고, 종료는 우클릭 메뉴에만 있다."""
        for btn in self.buttons.values():
            btn.pack_forget()
        if not self._dock_mini():
            for name, btn in self.buttons.items():
                if not (name == "quit" and self.dock.get()):
                    btn.pack(side="right")
        if self.mini:
            self.top.pack_configure(pady=2 if self.dock.get() else 6)

    def set_opacity(self, value):
        value = round(max(0.2, min(1.0, value)), 2)
        self.opacity.set(value)
        if not self._dock_mini():  # 작업표시줄 위 요약은 늘 불투명 (배경을 작업표시줄과 맞추므로)
            self.root.attributes("-alpha", value)
        self.state["opacity"] = value
        if value < 1.0:
            self.state["opacity_low"] = value  # ◐ 버튼이 돌아갈 투명 단계
        if self._save_job:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(400, lambda: save_json(STATE_PATH, self.state))

    def toggle_opacity(self):
        if self.opacity.get() >= 0.99:
            self.set_opacity(self.state.get("opacity_low", 0.5))
        else:
            self.set_opacity(1.0)

    def _wheel(self, e):
        self.set_opacity(self.opacity.get() + (0.05 if e.delta > 0 else -0.05))

    def _keep_on_screen(self):
        """창이 커져 모니터 밖으로 삐져나가면, 지금 있는 모니터 안으로만 당겨 온다."""
        if self.dock.get():
            self._place_docked()
            return
        self.root.update_idletasks()
        x0, y0 = self.root.winfo_x(), self.root.winfo_y()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        area = fullscreen.work_area(x0 + w // 2, y0 + min(h, 40) // 2)
        x = max(area.left, min(x0, area.right - w))
        y = max(area.top, min(y0, area.bottom - h))
        if (x, y) != (x0, y0):
            self.root.geometry(f"+{x}+{y}")

    def _tick(self):
        try:
            for s in self.sections:
                s.refresh_status()
            self._update_summary()  # 시간이 지나 오래된 값이 된 항목을 흐리게
            if not self.dock.get() and not self.hidden:
                self._keep_on_screen()  # 모니터를 빼거나 해상도가 바뀌어 화면 밖에 남은 경우
        except Exception:  # noqa: BLE001
            log_exception()
        self.root.after(30000, self._tick)

    def refresh_all(self):
        for w in self.workers:
            w.provider.invalidate()
            w.wake.set()

    # ---- 창 위치 / 드래그 ----
    def _place(self):
        if self.dock.get():
            self._place_docked()
            return
        self.root.update_idletasks()
        x, y = self.state.get("x"), self.state.get("y")
        # 저장된 위치가 어느 모니터에든 있으면 그대로 (모니터를 뺐으면 메인 모니터 오른쪽 위로)
        if x is None or y is None or fullscreen.work_area(x + 20, y + 10, nearest=False) is None:
            area = fullscreen.work_area(0, 0)
            x, y = area.right - self.root.winfo_reqwidth() - 24, area.top + 48
        self.root.geometry(f"+{x}+{y}")
        self._keep_on_screen()  # 저장 위치가 모니터 걸쳐 일부만 화면 안에 있는 경우

    def _place_docked(self, right=None):
        """접으면 작업표시줄 안, 펼치면 그 바로 위 (규칙은 dock_geometry). 값이 길어져도 자리가 밀리지 않게
        오른쪽 끝(dock_right)을 고정하고, 모니터는 dock_y로 고른다.
        복제 창을 눌러 펼쳤으면(expand_anchor) 그 모니터에서 펼치고, 본 창의 저장 위치는 건드리지 않는다.
        자동 숨김 작업표시줄이 내려가 있으면 bar_hidden을 켠다(_apply_visibility가 숨김)."""
        self.root.update_idletasks()
        w, h = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        anchored = not self.mini and self.expand_anchor is not None
        if anchored:
            right, point = self.expand_anchor[0], self.expand_anchor[1]
        else:
            right = self.state.get("dock_right") if right is None else right
            # 처음 붙일 때(dock 좌표 없음)는 떠 있던 창의 저장 위치가 있는 모니터를 쓴다
            point = (right - w // 2 if right is not None else self.state.get("x", self.root.winfo_x()) + 20,
                     self.state.get("dock_y", self.state.get("y", self.root.winfo_y()) + 10))
        g = dock_geometry(right, point, w, h, self.mini)
        if not anchored:
            self.state["dock_right"], self.state["dock_y"] = g.x + w, g.mon.top + 10
        self.bar_auto_hide, self.bar_hidden, self.dock_bar = g.auto_hide, g.hidden, g.bar
        if g.hidden:
            return
        if (g.x, g.y) != (self.root.winfo_x(), self.root.winfo_y()):
            self.root.geometry(f"+{g.x}+{g.y}")

    def _drag_start(self, e):
        try:
            top = e.widget.winfo_toplevel()  # 본 창인지, 다른 모니터의 복제 창인지
        except (AttributeError, tk.TclError):
            top = self.root
        self.drag = (e.x_root - top.winfo_x(), e.y_root - top.winfo_y(), False, top)

    def _drag_end(self, e):
        """끌기가 끝나면 상태를 지운다. 남겨 두면 작업표시줄 모드의 자동 위치 맞춤이 다음 클릭까지 멈춘다."""
        moved = self.drag and self.drag[2]
        self.drag = None
        if moved and not self.dock.get():
            self._keep_on_screen()

    def _drag_move(self, e):
        if not self.drag:
            return
        dx, dy, _, top = self.drag
        x, y = e.x_root - dx, e.y_root - dy
        if abs(x - top.winfo_x()) + abs(y - top.winfo_y()) > 2:
            mirror = next((m for m in self.mirrors.values() if m.win is top), None)
            if mirror is None and (top is not self.root or (self.dock.get() and self.expand_anchor)):
                return  # 메뉴 등 다른 창, 또는 다른 모니터에서 잠깐 펼친 본 창은 끌지 않는다
            self.drag = (dx, dy, True, top)
            if mirror:  # 복제 창은 자기 모니터의 작업표시줄을 따라 가로로만
                mirror.place(x + top.winfo_reqwidth())
            elif self.dock.get():  # 작업표시줄을 따라 가로로만 움직인다 (위아래로 끌면 다른 모니터로)
                self.state["dock_y"] = e.y_root
                self._place_docked(x + self.root.winfo_reqwidth())
            else:
                self.root.geometry(f"+{x}+{y}")
                self.state["x"], self.state["y"] = x, y
            if self._save_job:
                self.root.after_cancel(self._save_job)
            self._save_job = self.root.after(400, lambda: save_json(STATE_PATH, self.state))

    # ---- 우클릭 메뉴 ----
    def _menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="지금 새로고침", command=self.refresh_all)
        op = tk.Menu(m, tearoff=0)
        for v in (1.0, 0.9, 0.8, 0.7, 0.55, 0.4, 0.25):
            op.add_radiobutton(label=f"{int(v * 100)}%", value=v, variable=self.opacity,
                               command=lambda v=v: self.set_opacity(v))
        m.add_cascade(label="투명도 (휠로도 조절)", menu=op)
        m.add_command(label="펼치기" if self.mini else "최소화", command=self.toggle_mini)
        m.add_separator()
        pm, _vars = self._provider_menu(m)
        m.add_cascade(label="표시할 AI", menu=pm)
        m.add_command(label="설정 열기 (config.json)", command=lambda: os.startfile(CONFIG_PATH))
        m.add_command(label="설정 다시 불러오기", command=self.load)
        thresholds = "·".join(str(t) for t in self.alerts.thresholds)
        m.add_checkbutton(label=f"한도 알림 ({thresholds}%)", variable=self.alerts_on, command=self._toggle_alerts)
        m.add_checkbutton(label="작업 표시줄에 붙이기", variable=self.dock, command=self._toggle_dock)
        m.add_checkbutton(label="   다른 모니터 작업 표시줄에도 표시", variable=self.dock_all,
                          command=self._toggle_dock_all, state="normal" if self.dock.get() else "disabled")
        m.add_checkbutton(label="전체화면일 때 숨기기", variable=self.auto_hide, command=self._toggle_auto_hide)
        m.add_checkbutton(label="Windows 시작 시 실행", variable=self.startup, command=self._toggle_startup)
        m.add_separator()
        m.add_command(label="종료", command=self.quit)
        self.menu_open = True  # 메뉴가 떠 있는 동안 펼친 창을 접지 않는다 (Windows에서는 메뉴가 닫힐 때까지 반환하지 않음)
        try:
            m.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu_open = False
            try:
                m.grab_release()
            except tk.TclError:  # "종료"를 눌러 창이 이미 없어진 경우
                pass

    def _toggle_startup(self):
        if self.startup.get():
            pythonw = pythonw_path()
            script = os.path.abspath(__file__)
            with open(STARTUP_PATH, "w", encoding="utf-16") as f:
                f.write(f'CreateObject("WScript.Shell").Run """{pythonw}"" ""{script}""", 0, False\r\n')
        elif os.path.exists(STARTUP_PATH):
            os.remove(STARTUP_PATH)

    def quit(self):
        save_json(STATE_PATH, self.state)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    # 중복 실행 방지
    ctypes.windll.kernel32.CreateMutexW(None, False, "AIUsageWidget_SingleInstance")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return
    os.chdir(HERE)
    ensure_start_menu_shortcut()
    Widget().run()


if __name__ == "__main__":
    main()
