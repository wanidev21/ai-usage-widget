"""Win32 도우미 — 모니터·작업 영역, 작업표시줄 위치와 색, z 순서, 전체화면 감지(영상·게임·F11 브라우저),
포커스 없이 숨기기/보이기. ctypes 선언은 프로세스 전체에서 공유되므로 이 모듈에서만 한다.

최대화한 일반 창은 작업표시줄이 보이므로 전체화면으로 치지 않는다(모니터 전체를 덮어야 함).
"""
import ctypes
import os
import ctypes.wintypes as W

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
gdi32 = ctypes.windll.gdi32


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]


class _MonitorInfoEx(_MonitorInfo):
    _fields_ = [("szDevice", W.WCHAR * 32)]


class _DevMode(ctypes.Structure):
    # DEVMODEW의 공용체는 화면 장치에 쓰는 멤버로 선언한다.
    _fields_ = [
        ("dmDeviceName", W.WCHAR * 32),
        ("dmSpecVersion", W.WORD),
        ("dmDriverVersion", W.WORD),
        ("dmSize", W.WORD),
        ("dmDriverExtra", W.WORD),
        ("dmFields", W.DWORD),
        ("dmPosition", W.POINT),
        ("dmDisplayOrientation", W.DWORD),
        ("dmDisplayFixedOutput", W.DWORD),
        ("dmColor", W.SHORT),
        ("dmDuplex", W.SHORT),
        ("dmYResolution", W.SHORT),
        ("dmTTOption", W.SHORT),
        ("dmCollate", W.SHORT),
        ("dmFormName", W.WCHAR * 32),
        ("dmLogPixels", W.WORD),
        ("dmBitsPerPel", W.DWORD),
        ("dmPelsWidth", W.DWORD),
        ("dmPelsHeight", W.DWORD),
        ("dmDisplayFlags", W.DWORD),
        ("dmDisplayFrequency", W.DWORD),
        ("dmICMMethod", W.DWORD),
        ("dmICMIntent", W.DWORD),
        ("dmMediaType", W.DWORD),
        ("dmDitherType", W.DWORD),
        ("dmReserved1", W.DWORD),
        ("dmReserved2", W.DWORD),
        ("dmPanningWidth", W.DWORD),
        ("dmPanningHeight", W.DWORD),
    ]


# user32 함수 선언은 프로세스 전체에서 공유되므로 이 모듈 한 곳에서만 한다
user32.GetForegroundWindow.restype = W.HWND
user32.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
user32.MonitorFromWindow.restype = W.HMONITOR
user32.MonitorFromPoint.argtypes = [W.POINT, W.DWORD]
user32.MonitorFromPoint.restype = W.HMONITOR
user32.GetMonitorInfoW.argtypes = [W.HMONITOR, ctypes.POINTER(_MonitorInfo)]
user32.GetMonitorInfoW.restype = W.BOOL
user32.EnumDisplaySettingsW.argtypes = [W.LPCWSTR, W.DWORD, ctypes.POINTER(_DevMode)]
user32.EnumDisplaySettingsW.restype = W.BOOL
user32.GetAncestor.argtypes = [W.HWND, ctypes.c_uint]
user32.GetAncestor.restype = W.HWND
user32.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowW.restype = W.HWND
user32.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
user32.FindWindowExW.restype = W.HWND
user32.GetWindow.argtypes = [W.HWND, ctypes.c_uint]
user32.GetWindow.restype = W.HWND
user32.GetWindowLongW.argtypes = [W.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
user32.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [W.HWND]
user32.IsIconic.argtypes = [W.HWND]
user32.IsZoomed.argtypes = [W.HWND]
user32.IsWindow.argtypes = [W.HWND]
user32.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
_MONITORENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HMONITOR, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)
user32.EnumDisplayMonitors.argtypes = [W.HDC, ctypes.POINTER(W.RECT), _MONITORENUMPROC, W.LPARAM]
_WNDENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
user32.EnumWindows.argtypes = [_WNDENUMPROC, W.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
user32.GetWindowThreadProcessId.restype = W.DWORD
user32.GetDC.argtypes = [W.HWND]
user32.GetDC.restype = W.HDC
user32.ReleaseDC.argtypes = [W.HWND, W.HDC]
gdi32.CreateCompatibleDC.argtypes = [W.HDC]
gdi32.CreateCompatibleDC.restype = W.HDC
gdi32.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = W.HBITMAP
gdi32.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
gdi32.SelectObject.restype = W.HGDIOBJ
gdi32.BitBlt.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         W.HDC, ctypes.c_int, ctypes.c_int, W.DWORD]
gdi32.GetDIBits.argtypes = [W.HDC, W.HBITMAP, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p,
                            ctypes.c_void_p, ctypes.c_uint]
gdi32.DeleteObject.argtypes = [W.HGDIOBJ]
gdi32.DeleteDC.argtypes = [W.HDC]
SRCCOPY = 0x00CC0020


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                ("biClrImportant", W.DWORD)]

MONITOR_DEFAULTTONEAREST = 2
ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
GA_ROOT = 2
GW_HWNDPREV = 3
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = W.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
DWMWA_CLOAKED = 14
# 바탕화면과 작업표시줄도 모니터를 덮으므로 제외
IGNORED_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def _monitor_info(monitor):
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    user32.GetMonitorInfoW(monitor, ctypes.byref(info))
    return info


def work_area(x, y, nearest=True):
    """(x, y)가 있는 모니터의 작업 영역(작업표시줄 제외). 보조 모니터의 음수 좌표도 처리.
    nearest=False면 그 점이 어느 모니터에도 없을 때 None."""
    monitor = user32.MonitorFromPoint(W.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST if nearest else 0)
    return _monitor_info(monitor).rcWork if monitor else None


def monitors():
    """연결된 모든 모니터의 [(전체 영역, 작업 영역)]."""
    found = []

    def cb(hmon, hdc, rect, data):
        info = _monitor_info(hmon)
        found.append((info.rcMonitor, info.rcWork))
        return True
    user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(cb), 0)
    return found


def rect_key(r):
    """모니터를 구분하는 문자열 (state.json 키). 핸들은 화면 구성이 바뀌면 달라지므로 좌표로 한다."""
    return f"{r.left},{r.top},{r.right},{r.bottom}"


def monitor_rects(x, y):
    """(x, y)에서 가장 가까운 모니터의 (전체 영역, 작업 영역)."""
    info = _monitor_info(user32.MonitorFromPoint(W.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST))
    return info.rcMonitor, info.rcWork


def tray_left(mon):
    """모니터 mon에 있는 주 작업표시줄의 알림 영역(시계 포함) 왼쪽 x. 없으면 None."""
    tray = user32.FindWindowW("Shell_TrayWnd", None)
    notify = user32.FindWindowExW(tray, None, "TrayNotifyWnd", None) if tray else None
    if not notify:
        return None
    rect = W.RECT()
    user32.GetWindowRect(notify, ctypes.byref(rect))
    return rect.left if mon.left <= rect.left < mon.right and mon.top <= rect.top < mon.bottom else None


def _class_name(hwnd):
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, buf, 64)
    return buf.value


def _rect(hwnd):
    r = W.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r


def taskbar(mon):
    """모니터 mon의 작업표시줄 → (있는지, 보이는 부분 (left, top, right, bottom) 또는 None).

    (False, None): 이 모니터에는 작업표시줄이 없음 ("모든 디스플레이에 작업 표시줄 표시"를 끈 보조 모니터 등)
    (True, None):  자동 숨김으로 내려가 있음 — 숨을 때 창이 모니터 밖으로 밀려나 몇 픽셀만 겹친다
    탐색기가 다시 시작되면 창 핸들이 바뀌므로 매번 새로 찾는다."""
    for cls in TASKBAR_CLASSES:
        hwnd = user32.FindWindowExW(None, None, cls, None)
        while hwnd:
            if user32.IsWindowVisible(hwnd):
                r = _rect(hwnd)
                left, top = max(r.left, mon.left), max(r.top, mon.top)
                right, bottom = min(r.right, mon.right), min(r.bottom, mon.bottom)
                cx, cy = (r.left + r.right) // 2, (r.top + r.bottom) // 2
                if mon.left <= cx < mon.right and mon.top <= cy < mon.bottom or right > left and bottom > top:
                    # 겹친 두께가 몇 픽셀뿐이면 자동 숨김으로 들어간 상태
                    if min(right - left, bottom - top) > 8:
                        return True, (left, top, right, bottom)
                    return True, None
            hwnd = user32.FindWindowExW(None, hwnd, cls, None)
    return False, None


def _physical_row(left, top, width):
    """시작점이 속한 모니터 기준으로 화면 DC에 쓸 물리 좌표와 폭을 구한다."""
    monitor = user32.MonitorFromPoint(W.POINT(left, top), 0)
    info = _MonitorInfoEx(cbSize=ctypes.sizeof(_MonitorInfoEx))
    if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)) or not info.szDevice:
        return left, top, width
    mode = _DevMode(dmSize=ctypes.sizeof(_DevMode))
    if not user32.EnumDisplaySettingsW(info.szDevice, ENUM_CURRENT_SETTINGS, ctypes.byref(mode)):
        return left, top, width
    mon = info.rcMonitor
    logical_width, logical_height = mon.right - mon.left, mon.bottom - mon.top
    if min(logical_width, logical_height, mode.dmPelsWidth, mode.dmPelsHeight) <= 0:
        return left, top, width
    # 모니터 원점을 기준으로 배율을 적용하고, 물리 원점으로 옮긴다.
    x = (left - mon.left) * mode.dmPelsWidth // logical_width
    y = (top - mon.top) * mode.dmPelsHeight // logical_height
    end = (left - mon.left + width) * mode.dmPelsWidth // logical_width
    return mode.dmPosition.x + x, mode.dmPosition.y + y, max(1, end - x)


def grab_row(left, top, width):
    """화면의 한 줄(가로 width 픽셀)을 [(r, g, b)]로 읽는다. 실패하면 []."""
    if width <= 0:
        return []
    left, top, physical_width = _physical_row(left, top, width)
    hdc = user32.GetDC(None)
    if not hdc:
        return []
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, physical_width, 1)
    old = gdi32.SelectObject(mdc, bmp)
    try:
        if not gdi32.BitBlt(mdc, 0, 0, physical_width, 1, hdc, left, top, SRCCOPY):
            return []
        bmi = _BitmapInfoHeader(biSize=ctypes.sizeof(_BitmapInfoHeader), biWidth=physical_width, biHeight=-1,
                                biPlanes=1, biBitCount=32, biCompression=0)
        buf = ctypes.create_string_buffer(physical_width * 4)
        gdi32.SelectObject(mdc, old)  # GetDIBits 전에 비트맵을 DC에서 빼야 한다
        old = None
        if not gdi32.GetDIBits(mdc, bmp, 0, 1, buf, ctypes.byref(bmi), 0):
            return []
        raw = buf.raw
        # 호출자가 픽셀 인덱스를 논리 x 좌표로 쓰므로 요청한 개수로 다시 표본을 뽑는다.
        offsets = (4 * (i * physical_width // width) for i in range(width))
        return [(raw[i + 2], raw[i + 1], raw[i]) for i in offsets]  # BGRA → RGB
    finally:
        if old:
            gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(None, hdc)


def below_taskbar(hwnd):
    """작업표시줄이 위젯보다 위(z 순서)에 있으면 True. 맨 위 창들 사이에서만 위로 거슬러 올라간다."""
    h = user32.GetWindow(hwnd, GW_HWNDPREV)
    for _ in range(500):  # 혹시 모를 순환을 막는 상한
        if not h:
            return False
        if _class_name(h) in TASKBAR_CLASSES:
            return True
        h = user32.GetWindow(h, GW_HWNDPREV)
    return False


def foreground():
    return user32.GetForegroundWindow()


def toplevel(hwnd):
    return user32.GetAncestor(hwnd, GA_ROOT)


def monitor_of(hwnd):
    return user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)


def taskbar_occupants(bar):
    """작업표시줄 bar(left, top, right, bottom) 안에 올라가 있는 다른 프로그램의 창(PC 모니터 위젯 등) 사각형 목록.
    작업표시줄 모드의 기본 위치가 이런 창과 겹치지 않게 쓴다. 이 프로세스의 창과 작업표시줄 자신은 뺀다."""
    me = os.getpid()
    found = []

    def visit(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or _cloaked(hwnd):
                return True
            pid = W.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == me or _class_name(hwnd) in IGNORED_CLASSES | {"tooltips_class32"}:
                return True
            if user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT:  # 클릭이 통과하는 오버레이
                return True
            r = _rect(hwnd)
            # 작업표시줄 두께 안에 들어 있고(위아래 2px 허용) 작업표시줄 폭의 절반보다 작은 창만
            if (r.right > r.left and r.top >= bar[1] - 2 and r.bottom <= bar[3] + 2
                    and r.right > bar[0] and r.left < bar[2] and r.right - r.left < (bar[2] - bar[0]) // 2):
                found.append((r.left, r.top, r.right, r.bottom))
        except Exception:  # noqa: BLE001 — 창 하나를 못 읽어도 나머지는 본다
            pass
        return True

    try:
        user32.EnumWindows(_WNDENUMPROC(visit), 0)
    except OSError:
        return []
    return found


def _cloaked(hwnd):
    value = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    return value.value != 0


def is_fullscreen(hwnd, ignore=None):
    if not hwnd or hwnd == ignore or not user32.IsWindow(hwnd):
        return False
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or _cloaked(hwnd):
        return False
    if _class_name(hwnd) in IGNORED_CLASSES:
        return False
    # 작업표시줄이 자동 숨김이면 제목 표시줄 있는 최대화 창도 모니터 전체를 덮는다 — 전체화면이 아니다
    if user32.IsZoomed(hwnd) and user32.GetWindowLongW(hwnd, GWL_STYLE) & WS_CAPTION == WS_CAPTION:
        return False
    rect = _rect(hwnd)
    m = _monitor_info(monitor_of(hwnd)).rcMonitor
    return rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom


class FullscreenWatcher:
    """check()가 True면 위젯을 숨겨야 한다."""

    def __init__(self, own_hwnd):
        self.own = own_hwnd
        self.ours = {own_hwnd}  # 위젯이 만든 창들 (작업표시줄 복제 창 포함). 전환 판단에서 뺀다
        # 모니터 → 그 모니터에서 마지막으로 앞에 있던 전체화면 창. 포커스가 다른 모니터로 가도 계속 숨기려고
        # 모니터마다 따로 기억한다 (하나만 기억하면 다른 모니터의 전체화면 창이 덮어써 위젯이 다시 나타남).
        self.by_monitor = {}

    def check(self):
        fg = user32.GetForegroundWindow()
        if is_fullscreen(fg, self.own):
            self.by_monitor[monitor_of(fg)] = fg
        elif fg and fg not in self.ours and user32.IsWindowVisible(fg) and _class_name(fg) not in IGNORED_CLASSES:
            # 같은 모니터에서 일반 창으로 바꿨으면 전체화면 창은 그 뒤로 갔다 → 다시 보인다.
            # (작업표시줄·바탕화면을 누른 경우는 제외 — 영상 보다 작업표시줄을 눌러도 계속 숨김)
            self.by_monitor.pop(monitor_of(fg), None)
        for mon, hwnd in list(self.by_monitor.items()):
            if not is_fullscreen(hwnd, self.own) or monitor_of(hwnd) != mon:
                del self.by_monitor[mon]
        return self.covers(self.own)

    def covers(self, hwnd):
        """hwnd가 있는 모니터에 전체화면 창이 있는지 (check()가 갱신한 결과 기준)."""
        return monitor_of(hwnd) in self.by_monitor


def hide(hwnd):
    user32.ShowWindow(hwnd, SW_HIDE)


def keep_topmost(hwnd):
    """작업표시줄을 클릭하면 작업표시줄이 위젯 위로 올라오므로 다시 맨 위로 올린다."""
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def show(hwnd):
    """포커스를 빼앗지 않고 다시 표시하고 맨 위로."""
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
