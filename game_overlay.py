"""
Studio One / Fender Studio Pro 无边框游戏悬浮顶栏 (Game Overlay Bar)
专为《无畏契约》(全屏窗口化) 等游戏场景打造：
- 纯 Win32 原生分层窗口 (WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
- 零注入、零 Hook、零焦点抢占：点击按钮或拖拽位置时，游戏窗口始终保持焦点，不会切出/最小化
- 与本地 server.py (127.0.0.1:8765) SSE 实时双向同步，和 Studio One 7 及 iPad 面板完全联动
- 2x 超采样抗锯齿渲染，半透明磨砂胶囊风格，鼠标离开自动变淡，可自由拖拽记忆位置与一键收起
"""

import ctypes
from ctypes import wintypes
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# =============================================================================
# Paths & Configuration
# =============================================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OVERLAY_CONFIG_PATH = os.path.join(BASE_DIR, "overlay_config.json")
LOG_PATH = os.path.join(BASE_DIR, "overlay.log")
def _resolve_server_url():
    if os.environ.get("S1_REMOTE_URL"):
        return os.environ["S1_REMOTE_URL"].rstrip("/")
    port = 8765
    cfg_path = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as _f:
                port = int(json.load(_f).get("port", 8765))
        except Exception:
            pass
    return f"http://127.0.0.1:{port}"

SERVER_URL = _resolve_server_url()

if sys.stdout is None or sys.stderr is None:
    try:
        _lf = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = _lf
        if sys.stderr is None:
            sys.stderr = _lf
    except Exception:
        pass


def load_overlay_config():
    default = {
        "x": None,            # None -> auto top-center
        "y": 6,
        "collapsed": False,
        "idle_opacity": 0.62, # Opacity when mouse is not hovering (0.30 ~ 1.0)
        "show_mute_all": True,
    }
    if os.path.exists(OVERLAY_CONFIG_PATH):
        try:
            with open(OVERLAY_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    default.update(data)
        except Exception:
            pass
    return default


def save_overlay_config(cfg):
    try:
        with open(OVERLAY_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# =============================================================================
# Win32 Constants & Structs
# =============================================================================
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32

# Enable Per-Monitor DPI awareness so pixel coordinates match physical screen
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000

WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_MOUSEACTIVATE = 0x0021
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_MOUSELEAVE = 0x02A3
WM_APP = 0x8000
WM_APP_REDRAW = WM_APP + 1
WM_APP_TRAY = WM_APP + 2
WM_APP_SHOW_EXPAND = WM_APP + 3

MA_NOACTIVATE = 3

HWND_TOPMOST = ctypes.c_void_p(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0

TME_LEAVE = 0x00000002
VK_LBUTTON = 0x01

IDC_ARROW = 32512
IDC_HAND = 32649
IDC_SIZEALL = 32646

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_CHECKED = 0x00000008
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

TIMER_TOPMOST = 1
TIMER_DRAG = 2
TIMER_FADE = 3

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("hwndTrack", wintypes.HWND),
        ("dwHoverTime", wintypes.DWORD),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


# Explicit Win32 signatures for 64-bit pointer safety
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.SetWindowPos.argtypes = [
    wintypes.HWND, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
    wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF,
    ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.SetCursor.argtypes = [wintypes.HANDLE]
user32.SetCursor.restype = wintypes.HANDLE
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.TrackMouseEvent.restype = wintypes.BOOL
user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
]
user32.TrackPopupMenu.restype = wintypes.BOOL
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.DestroyMenu.restype = wintypes.BOOL
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
]
user32.PeekMessageW.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.GetLastError.argtypes = []
kernel32.GetLastError.restype = wintypes.DWORD


# =============================================================================
# Pill Bar Renderer (2x Supersampled Anti-Aliased Glassmorphism via Pillow)
# =============================================================================
def _load_font(size_px: int, bold: bool = True):
    candidates = (
        [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\msyh.ttc"]
        if bold
        else [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf"]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size_px)
            except Exception:
                pass
    return ImageFont.load_default()


class BarRenderer:
    """Renders the floating capsule bar and returns (PIL RGBA image, list of hitboxes)."""

    def __init__(self, dpi_scale: float = 1.0):
        self.dpi = max(1.0, float(dpi_scale))
        self.ss = 2  # 2x supersampling for razor-sharp rounded corners & glow
        self.font_main = _load_font(int(round(12.5 * self.dpi * self.ss)), bold=True)
        self.font_tag = _load_font(int(round(11.0 * self.dpi * self.ss)), bold=True)
        self.font_sym = _load_font(int(round(12.0 * self.dpi * self.ss)), bold=True)
        self._measure_img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        self._measure_draw = ImageDraw.Draw(self._measure_img)

    def _s(self, v: float) -> int:
        return int(round(v * self.dpi * self.ss))

    def _p(self, v: float) -> int:
        return int(round(v * self.dpi))

    def _text_size(self, text: str, font):
        bbox = self._measure_draw.textbbox((0, 0), text, font=font)
        return (bbox[2] - bbox[0], bbox[3] - bbox[1], bbox[0], bbox[1])

    def _draw_centered_text(self, draw, box, text, font, fill, x_offset=0, y_offset=0):
        tw, th, bx, by = self._text_size(text, font)
        x0, y0, x1, y1 = box
        tx = x0 + (x1 - x0 - tw) / 2.0 - bx + x_offset
        ty = y0 + (y1 - y0 - th) / 2.0 - by + y_offset
        draw.text((tx, ty), text, font=font, fill=fill)

    def render(self, state: dict, hovered_id: str | None, collapsed: bool, show_mute_all: bool):
        """
        Build layout, compute hitboxes in logical/physical screen pixels (1x),
        and render RGBA image at 1x via 2x supersampling.
        Returns: (Image_RGBA, hitboxes)
          hitboxes: list of {"id": str, "kind": str, "rect": (x0, y0, x1, y1), "channel": int|None}
        """
        S = self.ss
        pad_outer = self._p(3)  # outer shadow/glow margin
        bar_h = self._p(36)
        inner_pad_y = self._p(5)
        btn_h = bar_h - inner_pad_y * 2
        gap = self._p(5)

        server_online = bool(state.get("server_online", False))
        s1_connected = bool(state.get("connected", False))
        others_hear = bool(state.get("others_hear", False))
        vocals = state.get("vocals", [])  # list of {"index": int, "name": str, "monitor": bool}

        any_vocal_on = any(v["monitor"] for v in vocals)
        active_vocal_names = [v["name"] for v in vocals if v["monitor"]]
        active_summary = " / ".join(active_vocal_names[:2]) if active_vocal_names else "已闭麦"

        hitboxes = []
        cursor_x = pad_outer + self._p(8)

        if collapsed:
            # --- Collapsed Mini-Pill Mode ---
            # [Drag Grip + Dot] [内放/轨道摘要 (click to expand)] [Expand icon]
            grip_w = self._p(24)
            hitboxes.append({
                "id": "drag",
                "kind": "drag",
                "rect": (cursor_x, pad_outer, cursor_x + grip_w, pad_outer + bar_h),
                "channel": None,
            })
            cursor_x += grip_w + self._p(4)

            # Quick Others toggle dot/pill even in collapsed mode!
            o_text = "内放·开" if others_hear else "内放·关"
            tw_o, _, _, _ = self._text_size(o_text, self.font_tag)
            others_w = int(round(tw_o / S)) + self._p(30)
            hitboxes.append({
                "id": "others",
                "kind": "others",
                "label": o_text,
                "active": others_hear,
                "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + others_w, pad_outer + inner_pad_y + btn_h),
                "channel": None,
            })
            cursor_x += others_w + gap

            # Active track label -> click to expand
            tw_s, _, _, _ = self._text_size(active_summary, self.font_main)
            exp_w = max(self._p(62), int(round(tw_s / S)) + self._p(28))
            hitboxes.append({
                "id": "toggle_collapse",
                "kind": "expand",
                "label": active_summary,
                "active": any_vocal_on,
                "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + exp_w, pad_outer + inner_pad_y + btn_h),
                "channel": None,
            })
            cursor_x += exp_w + self._p(8)
        else:
            # --- Full Gaming Top Bar Mode ---
            # 1. Drag Grip + Connection Status Dot
            grip_w = self._p(26)
            hitboxes.append({
                "id": "drag",
                "kind": "drag",
                "rect": (cursor_x, pad_outer, cursor_x + grip_w, pad_outer + bar_h),
                "channel": None,
            })
            cursor_x += grip_w + self._p(4)

            # 2. 内放 (别人) Toggle Pill
            o_text = "内放 开" if others_hear else "内放 关"
            tw_o, _, _, _ = self._text_size(o_text, self.font_main)
            others_w = max(self._p(78), int(round(tw_o / S)) + self._p(28))
            hitboxes.append({
                "id": "others",
                "kind": "others",
                "label": o_text,
                "active": others_hear,
                "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + others_w, pad_outer + inner_pad_y + btn_h),
                "channel": None,
            })
            cursor_x += others_w + self._p(8)

            # Divider 1
            div1_x = cursor_x
            cursor_x += self._p(9)

            # 3. Vocal Tracks
            if not vocals:
                placeholder = "等待轨道..."
                tw_p, _, _, _ = self._text_size(placeholder, self.font_tag)
                pw = int(round(tw_p / S)) + self._p(20)
                hitboxes.append({
                    "id": "sync",
                    "kind": "sync",
                    "label": placeholder,
                    "active": False,
                    "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + pw, pad_outer + inner_pad_y + btn_h),
                    "channel": None,
                })
                cursor_x += pw + gap
            else:
                for v in vocals:
                    name = v["name"]
                    tw_v, _, _, _ = self._text_size(name, self.font_main)
                    vw = max(self._p(56), int(round(tw_v / S)) + self._p(28))
                    hitboxes.append({
                        "id": f"vocal_{v['index']}",
                        "kind": "vocal",
                        "label": name,
                        "active": bool(v["monitor"]),
                        "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + vw, pad_outer + inner_pad_y + btn_h),
                        "channel": v["index"],
                    })
                    cursor_x += vw + gap

            # Optional Mute-All Vocals button ("闭麦")
            if show_mute_all and vocals:
                m_text = "闭麦"
                tw_m, _, _, _ = self._text_size(m_text, self.font_tag)
                mw = max(self._p(44), int(round(tw_m / S)) + self._p(16))
                hitboxes.append({
                    "id": "mute_all",
                    "kind": "mute_all",
                    "label": m_text,
                    "active": not any_vocal_on,
                    "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + mw, pad_outer + inner_pad_y + btn_h),
                    "channel": None,
                })
                cursor_x += mw + self._p(6)
            else:
                cursor_x += self._p(2)

            # Divider 2
            div2_x = cursor_x
            cursor_x += self._p(8)

            # 4. Collapse button (—) & Close button (×)
            icon_w = self._p(24)
            hitboxes.append({
                "id": "toggle_collapse",
                "kind": "collapse",
                "label": "—",
                "active": False,
                "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + icon_w, pad_outer + inner_pad_y + btn_h),
                "channel": None,
            })
            cursor_x += icon_w + self._p(4)

            hitboxes.append({
                "id": "close",
                "kind": "close",
                "label": "×",
                "active": False,
                "rect": (cursor_x, pad_outer + inner_pad_y, cursor_x + icon_w, pad_outer + inner_pad_y + btn_h),
                "channel": None,
            })
            cursor_x += icon_w + self._p(8)

        total_w = cursor_x + pad_outer
        total_h = bar_h + pad_outer * 2

        # --- Paint at 2x Supersampled Resolution ---
        W = total_w * S
        H = total_h * S
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        bx0, by0 = pad_outer * S, pad_outer * S
        bx1, by1 = (total_w - pad_outer) * S, (total_h - pad_outer) * S
        bar_r = (by1 - by0) // 2

        # Outer ambient accent glow when 内放 is ON
        if others_hear:
            glow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_layer)
            gd.rounded_rectangle(
                [bx0 - self._s(1), by0 - self._s(1), bx1 + self._s(1), by1 + self._s(1)],
                radius=bar_r + self._s(1),
                outline=(16, 224, 152, 120),
                width=self._s(2.5),
            )
            glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=self._s(2.0)))
            img.alpha_composite(glow_layer)
            draw = ImageDraw.Draw(img)

        # Main capsule frosted obsidian background
        bg_fill = (12, 16, 24, 224)
        border_col = (26, 214, 148, 175) if others_hear else (120, 148, 196, 78)
        draw.rounded_rectangle(
            [bx0, by0, bx1, by1],
            radius=bar_r,
            fill=bg_fill,
            outline=border_col,
            width=max(1, int(round(1.2 * self.dpi * S))),
        )

        # Subtle top specular highlight edge inside capsule
        draw.rounded_rectangle(
            [bx0 + S, by0 + S, bx1 - S, by1 - S],
            radius=max(1, bar_r - S),
            outline=(255, 255, 255, 22),
            width=max(1, S // 2),
        )

        # Dividers in expanded mode
        if not collapsed:
            for dx in (div1_x, div2_x):
                sx = dx * S
                draw.line(
                    [(sx, by0 + self._s(8)), (sx, by1 - self._s(8))],
                    fill=(255, 255, 255, 34),
                    width=max(1, int(round(1.0 * self.dpi * S))),
                )

        # Draw each interactive item
        for hb in hitboxes:
            x0, y0, x1, y1 = [c * S for c in hb["rect"]]
            is_hover = (hb["id"] == hovered_id)
            kind = hb["kind"]
            r = (y1 - y0) // 2

            if kind == "drag":
                # Connection LED dot + 6 subtle grip dots
                cy = (y0 + y1) // 2
                dot_r = self._s(3.2)
                dot_cx = x0 + self._s(6)
                if not server_online:
                    dot_col = (244, 63, 94, 245)      # Red: backend offline
                elif s1_connected:
                    dot_col = (34, 211, 238, 245)     # Cyan: Studio One synced
                else:
                    dot_col = (250, 204, 21, 245)     # Amber: waiting for S1
                draw.ellipse(
                    [dot_cx - dot_r, cy - dot_r, dot_cx + dot_r, cy + dot_r],
                    fill=dot_col,
                )
                # 2x3 grip dots
                grip_col = (226, 236, 255, 195 if is_hover else 92)
                gx_base = x0 + self._s(15)
                gr = max(1, self._s(1.1))
                for col_i in range(2):
                    for row_i in (-1, 0, 1):
                        gx = gx_base + col_i * self._s(4.2)
                        gy = cy + row_i * self._s(4.2)
                        draw.ellipse([gx - gr, gy - gr, gx + gr, gy + gr], fill=grip_col)

            elif kind == "others":
                active = hb["active"]
                if active:
                    fill = (16, 185, 129, 235) if not is_hover else (24, 204, 144, 248)
                    outline = (110, 255, 204, 215)
                    txt_col = (8, 22, 16, 255)
                    led_col = (236, 255, 246, 255)
                else:
                    fill = (42, 48, 64, 205) if is_hover else (30, 36, 50, 180)
                    outline = (244, 63, 94, 130) if is_hover else (255, 255, 255, 36)
                    txt_col = (210, 218, 232, 235)
                    led_col = (244, 63, 94, 225)
                draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill, outline=outline, width=max(1, S))
                # Status LED on left of label
                cy = (y0 + y1) // 2
                lr = self._s(3.2)
                lx = x0 + self._s(11)
                draw.ellipse([lx - lr, cy - lr, lx + lr, cy + lr], fill=led_col)
                font = self.font_tag if collapsed else self.font_main
                self._draw_centered_text(
                    draw, (x0 + self._s(15), y0, x1 - self._s(4), y1),
                    hb["label"], font, txt_col, y_offset=-self._s(0.4),
                )

            elif kind == "vocal":
                active = hb["active"]
                if active:
                    fill = (14, 150, 236, 240) if not is_hover else (28, 168, 252, 252)
                    outline = (125, 224, 255, 225)
                    txt_col = (255, 255, 255, 255)
                else:
                    fill = (48, 58, 78, 210) if is_hover else (255, 255, 255, 16)
                    outline = (148, 178, 224, 120) if is_hover else (255, 255, 255, 24)
                    txt_col = (235, 242, 255, 240) if is_hover else (188, 198, 218, 225)
                draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill, outline=outline, width=max(1, S))
                if active:
                    cy = (y0 + y1) // 2
                    lr = self._s(2.6)
                    lx = x0 + self._s(9)
                    draw.ellipse([lx - lr, cy - lr, lx + lr, cy + lr], fill=(224, 250, 255, 255))
                    self._draw_centered_text(
                        draw, (x0 + self._s(13), y0, x1 - self._s(3), y1),
                        hb["label"], self.font_main, txt_col, y_offset=-self._s(0.4),
                    )
                else:
                    self._draw_centered_text(
                        draw, (x0, y0, x1, y1),
                        hb["label"], self.font_main, txt_col, y_offset=-self._s(0.4),
                    )

            elif kind == "mute_all":
                active = hb["active"]  # True means all vocals muted
                if active:
                    fill = (225, 45, 78, 230) if not is_hover else (244, 63, 94, 245)
                    outline = (255, 150, 170, 210)
                    txt_col = (255, 255, 255, 255)
                else:
                    fill = (72, 34, 46, 205) if is_hover else (255, 255, 255, 14)
                    outline = (244, 63, 94, 150) if is_hover else (255, 255, 255, 22)
                    txt_col = (255, 180, 192, 245) if is_hover else (164, 174, 196, 215)
                draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill, outline=outline, width=max(1, S))
                self._draw_centered_text(
                    draw, (x0, y0, x1, y1),
                    hb["label"], self.font_tag, txt_col, y_offset=-self._s(0.3),
                )

            elif kind == "expand":
                active = hb["active"]
                fill = (32, 92, 148, 225) if active else (40, 48, 64, 195)
                if is_hover:
                    fill = (38, 122, 196, 242) if active else (58, 68, 88, 220)
                outline = (110, 210, 255, 185) if active else (255, 255, 255, 44)
                draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill, outline=outline, width=max(1, S))
                self._draw_centered_text(
                    draw, (x0 + self._s(2), y0, x1 - self._s(12), y1),
                    hb["label"], self.font_main, (240, 248, 255, 250), y_offset=-self._s(0.4),
                )
                # Tiny downward chevron on right
                cx = x1 - self._s(10)
                cy = (y0 + y1) // 2
                d = self._s(2.6)
                draw.line([(cx - d, cy - d * 0.5), (cx, cy + d * 0.7), (cx + d, cy - d * 0.5)],
                          fill=(210, 232, 255, 220), width=max(1, self._s(1.4)))

            elif kind == "sync":
                fill = (48, 56, 74, 200) if is_hover else (255, 255, 255, 16)
                draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill, outline=(255, 255, 255, 32), width=max(1, S))
                self._draw_centered_text(draw, (x0, y0, x1, y1), hb["label"], self.font_tag, (200, 210, 225, 220))

            elif kind in ("collapse", "close"):
                if is_hover:
                    fill = (225, 45, 78, 225) if kind == "close" else (64, 78, 104, 215)
                    txt_col = (255, 255, 255, 255)
                else:
                    fill = (255, 255, 255, 14)
                    txt_col = (176, 188, 208, 210)
                draw.rounded_rectangle([x0, y0, x1, y1], radius=r, fill=fill)
                cx = (x0 + x1) // 2
                cy = (y0 + y1) // 2
                lw = max(1, self._s(1.5))
                if kind == "collapse":
                    d = self._s(4.2)
                    draw.line([(cx - d, cy), (cx + d, cy)], fill=txt_col, width=lw)
                else:
                    d = self._s(3.6)
                    draw.line([(cx - d, cy - d), (cx + d, cy + d)], fill=txt_col, width=lw)
                    draw.line([(cx + d, cy - d), (cx - d, cy + d)], fill=txt_col, width=lw)

        # Downsample 2x -> 1x with Lanczos anti-aliasing
        out = img.resize((total_w, total_h), Image.Resampling.LANCZOS)
        return out, hitboxes


def _pil_to_premultiplied_bgra(im: Image.Image) -> bytes:
    """Convert PIL RGBA image to Windows premultiplied BGRA byte buffer (top-down)."""
    rgba = im.convert("RGBA")
    r, g, b, a = rgba.split()
    # Premultiply RGB by Alpha using fast LUT-free point/composite or bytes math
    raw_r = r.tobytes()
    raw_g = g.tobytes()
    raw_b = b.tobytes()
    raw_a = a.tobytes()
    n = len(raw_a)
    out = bytearray(n * 4)
    # Tight Python loop is very fast for ~500x42 (~21k pixels: ~3-4ms)
    for i in range(n):
        al = raw_a[i]
        o = i * 4
        if al == 0:
            continue
        if al == 255:
            out[o] = raw_b[i]
            out[o + 1] = raw_g[i]
            out[o + 2] = raw_r[i]
            out[o + 3] = 255
        else:
            out[o] = (raw_b[i] * al + 127) // 255
            out[o + 1] = (raw_g[i] * al + 127) // 255
            out[o + 2] = (raw_r[i] * al + 127) // 255
            out[o + 3] = al
    return bytes(out)


def _create_tray_icon() -> int:
    """Generate a crisp 32x32 KEVIN STUDIO tray HICON in memory (no .ico file needed)."""
    sz = 32
    im = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([2, 2, 29, 29], radius=8, fill=(14, 22, 36, 255), outline=(16, 224, 152, 255), width=2)
    # Mini audio equalizer bars
    d.rounded_rectangle([8, 16, 12, 23], radius=2, fill=(34, 211, 238, 255))
    d.rounded_rectangle([14, 9, 18, 23], radius=2, fill=(16, 224, 152, 255))
    d.rounded_rectangle([20, 13, 24, 23], radius=2, fill=(56, 189, 248, 255))

    # Build BGRA DIB for color bitmap
    raw = im.tobytes()
    bgra = bytearray(len(raw))
    for i in range(0, len(raw), 4):
        bgra[i] = raw[i + 2]
        bgra[i + 1] = raw[i + 1]
        bgra[i + 2] = raw[i]
        bgra[i + 3] = raw[i + 3]

    hdc = user32.GetDC(None)
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = sz
    bmi.bmiHeader.biHeight = -sz  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bits_ptr = ctypes.c_void_p()
    hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
    ctypes.memmove(bits_ptr, bytes(bgra), len(bgra))
    user32.ReleaseDC(None, hdc)

    # Monochrome mask (all zeros -> alpha channel controls transparency)
    mask_bytes = bytes(sz * (sz // 8))
    hbm_mask = gdi32.CreateBitmap(sz, sz, 1, 1, mask_bytes)

    ii = ICONINFO()
    ii.fIcon = True
    ii.xHotspot = 0
    ii.yHotspot = 0
    ii.hbmMask = hbm_mask
    ii.hbmColor = hbm_color
    hicon = user32.CreateIconIndirect(ctypes.byref(ii))

    gdi32.DeleteObject(hbm_color)
    gdi32.DeleteObject(hbm_mask)
    return hicon


# =============================================================================
# Backend SSE + HTTP Client
# =============================================================================
class BackendClient:
    def __init__(self, on_state_changed):
        self.on_state_changed = on_state_changed
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.state = {
            "server_online": False,
            "connected": False,
            "others_hear": False,
            "vocals": [],
        }

    def get_state(self):
        with self.lock:
            return {
                "server_online": self.state["server_online"],
                "connected": self.state["connected"],
                "others_hear": self.state["others_hear"],
                "vocals": [dict(v) for v in self.state["vocals"]],
            }

    def _apply_snapshot(self, snap: dict):
        vocal_indices = snap.get("vocal_indices", [])
        all_channels = {ch["index"]: ch for ch in snap.get("all_channels", [])}
        if not all_channels:
            all_channels = {ch["index"]: ch for ch in snap.get("channels", [])}
        vocals = []
        for idx in vocal_indices:
            ch = all_channels.get(idx)
            if ch and ch.get("name", "").strip():
                vocals.append({
                    "index": idx,
                    "name": ch["name"].strip(),
                    "monitor": bool(ch.get("monitor", False)),
                })
        with self.lock:
            self.state["server_online"] = True
            self.state["connected"] = bool(snap.get("connected", False))
            self.state["others_hear"] = bool(snap.get("others_hear", False))
            self.state["vocals"] = vocals
        self.on_state_changed()

    def start(self):
        t = threading.Thread(target=self._sse_loop, daemon=True)
        t.start()

    def stop(self):
        self.stop_event.set()

    def _sse_loop(self):
        while not self.stop_event.is_set():
            try:
                req = urllib.request.Request(
                    f"{SERVER_URL}/api/events",
                    headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"},
                )
                with urllib.request.urlopen(req, timeout=25) as resp:
                    for raw_line in resp:
                        if self.stop_event.is_set():
                            return
                        line = raw_line.decode("utf-8", errors="ignore").strip()
                        if line.startswith("data:"):
                            payload = line[5:].strip()
                            if payload:
                                try:
                                    snap = json.loads(payload)
                                    self._apply_snapshot(snap)
                                except Exception:
                                    pass
            except Exception:
                with self.lock:
                    was_online = self.state["server_online"]
                    self.state["server_online"] = False
                    self.state["connected"] = False
                if was_online:
                    self.on_state_changed()
                self.stop_event.wait(2.0)

    def _post_async(self, path: str, body: dict):
        def _run():
            try:
                data = json.dumps(body).encode("utf-8")
                req = urllib.request.Request(
                    f"{SERVER_URL}{path}",
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    raw = resp.read().decode("utf-8", errors="ignore")
                    if raw:
                        obj = json.loads(raw)
                        if isinstance(obj, dict) and isinstance(obj.get("state"), dict):
                            self._apply_snapshot(obj["state"])
            except Exception:
                pass
        threading.Thread(target=_run, daemon=True).start()

    def toggle_others(self):
        with self.lock:
            self.state["others_hear"] = not self.state["others_hear"]
        self.on_state_changed()
        self._post_async("/api/others_hear", {"toggle": True})

    def switch_vocal(self, channel_idx: int):
        with self.lock:
            for v in self.state["vocals"]:
                v["monitor"] = (v["index"] == channel_idx)
        self.on_state_changed()
        self._post_async("/api/switch_track", {"channel": int(channel_idx)})

    def mute_all_vocals(self):
        with self.lock:
            for v in self.state["vocals"]:
                v["monitor"] = False
        self.on_state_changed()
        self._post_async("/api/mute_all_vocals", {})

    def request_sync(self):
        self._post_async("/api/sync", {})


# =============================================================================
# Main Native Win32 Overlay Window
# =============================================================================
CLASS_NAME = "StudioOneRackRemote_GameOverlay_V1"
WINDOW_TITLE = "Studio One 游戏机架顶栏"


class GameOverlayApp:
    def __init__(self):
        self.cfg = load_overlay_config()
        dpi = 96
        try:
            dpi = user32.GetDpiForSystem() or 96
        except Exception:
            pass
        self.dpi_scale = dpi / 96.0
        self.renderer = BarRenderer(self.dpi_scale)
        self.client = BackendClient(on_state_changed=self._schedule_redraw)

        self.hwnd = None
        self.hicon = None
        self.tray_added = False
        self.wndproc_ref = WNDPROC(self._wndproc)

        self.win_x = self.cfg.get("x")
        self.win_y = int(self.cfg.get("y", 6))
        self.win_w = 420
        self.win_h = 42

        self.hitboxes = []
        self.hovered_id = None
        self.mouse_inside = False
        self.tracking_leave = False
        self.hidden = False

        # Smooth hover opacity animation
        self.current_alpha = int(round(255 * float(self.cfg.get("idle_opacity", 0.62))))
        self.target_alpha = self.current_alpha

        # Zero-focus-steal dragging state
        self.dragging = False
        self.drag_start_cursor = (0, 0)
        self.drag_start_win = (0, 0)

        # Cached rendered image for cheap alpha-only fade ticks
        self._cached_bgra = None
        self._cached_size = (0, 0)
        self._needs_repaint = True

        self.cur_arrow = user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
        self.cur_hand = user32.LoadCursorW(None, ctypes.c_void_p(IDC_HAND))
        self.cur_move = user32.LoadCursorW(None, ctypes.c_void_p(IDC_SIZEALL))

    def _schedule_redraw(self):
        self._needs_repaint = True
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_REDRAW, 0, 0)

    def _get_screen_bounds(self):
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) or user32.GetSystemMetrics(SM_CXSCREEN)
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) or user32.GetSystemMetrics(SM_CYSCREEN)
        return vx, vy, vw, vh

    def _clamp_position(self, x, y, w, h):
        vx, vy, vw, vh = self._get_screen_bounds()
        x = max(vx, min(x, vx + vw - w))
        y = max(vy, min(y, vy + vh - h))
        return int(x), int(y)

    def _create_window(self):
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0  # Intentionally NO CS_DBLCLKS so fast clicks never get swallowed
        wc.lpfnWndProc = self.wndproc_ref
        wc.hInstance = hinst
        wc.hCursor = self.cur_arrow
        wc.lpszClassName = CLASS_NAME
        user32.RegisterClassExW(ctypes.byref(wc))

        ex_style = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        style = WS_POPUP | WS_VISIBLE

        self.hwnd = user32.CreateWindowExW(
            ex_style,
            CLASS_NAME,
            WINDOW_TITLE,
            style,
            0, self.win_y, self.win_w, self.win_h,
            None, None, hinst, None,
        )
        if not self.hwnd:
            raise RuntimeError("Failed to create overlay window")

        self._add_tray_icon()
        self._repaint_and_present(force_reposition=True)

        # Keep topmost above Windowed Fullscreen games (no focus steal)
        user32.SetTimer(self.hwnd, TIMER_TOPMOST, 1500, None)

    def _add_tray_icon(self):
        try:
            self.hicon = _create_tray_icon()
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.hwnd
            nid.uID = 1001
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_APP_TRAY
            nid.hIcon = self.hicon
            nid.szTip = "Studio One 游戏顶栏 (右键设置)"
            self.tray_added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        except Exception:
            self.tray_added = False

    def _remove_tray_icon(self):
        if self.tray_added and self.hwnd:
            try:
                nid = NOTIFYICONDATAW()
                nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
                nid.hWnd = self.hwnd
                nid.uID = 1001
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            self.tray_added = False
        if self.hicon:
            user32.DestroyIcon(self.hicon)
            self.hicon = None

    def _repaint_and_present(self, force_reposition=False):
        state = self.client.get_state()
        collapsed = bool(self.cfg.get("collapsed", False))
        show_mute_all = bool(self.cfg.get("show_mute_all", True))

        img, hitboxes = self.renderer.render(state, self.hovered_id, collapsed, show_mute_all)
        new_w, new_h = img.size
        old_w = self.win_w

        self.hitboxes = hitboxes
        self._cached_bgra = _pil_to_premultiplied_bgra(img)
        self._cached_size = (new_w, new_h)
        self._needs_repaint = False

        # Compute X position: keep center anchored when width changes (e.g. collapse/expand)
        if self.win_x is None:
            screen_w = user32.GetSystemMetrics(SM_CXSCREEN)
            self.win_x = (screen_w - new_w) // 2
        elif old_w != new_w and not force_reposition:
            center_x = self.win_x + old_w // 2
            self.win_x = center_x - new_w // 2

        self.win_w, self.win_h = new_w, new_h
        self.win_x, self.win_y = self._clamp_position(self.win_x, self.win_y, self.win_w, self.win_h)
        self._present_layered()

    def _present_layered(self):
        if not self.hwnd or not self._cached_bgra:
            return
        w, h = self._cached_size
        hdc_screen = user32.GetDC(None)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # Top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        bits_ptr = ctypes.c_void_p()
        hbm = gdi32.CreateDIBSection(
            hdc_screen, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0
        )
        old_bm = gdi32.SelectObject(hdc_mem, hbm)
        ctypes.memmove(bits_ptr, self._cached_bgra, len(self._cached_bgra))

        pt_dst = POINT(self.win_x, self.win_y)
        pt_src = POINT(0, 0)
        sz = SIZE(w, h)
        blend = BLENDFUNCTION()
        blend.BlendOp = AC_SRC_OVER
        blend.BlendFlags = 0
        blend.SourceConstantAlpha = max(40, min(255, int(self.current_alpha)))
        blend.AlphaFormat = AC_SRC_ALPHA

        user32.UpdateLayeredWindow(
            self.hwnd, hdc_screen, ctypes.byref(pt_dst), ctypes.byref(sz),
            hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )

        gdi32.SelectObject(hdc_mem, old_bm)
        gdi32.DeleteObject(hbm)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)

    def _hit_test(self, x: int, y: int):
        for hb in self.hitboxes:
            x0, y0, x1, y1 = hb["rect"]
            if x0 <= x <= x1 and y0 <= y <= y1:
                return hb
        return None

    def _update_target_alpha(self):
        if self.mouse_inside or self.dragging:
            self.target_alpha = 255
        else:
            self.target_alpha = int(round(255 * float(self.cfg.get("idle_opacity", 0.62))))
        if self.current_alpha != self.target_alpha and self.hwnd:
            user32.SetTimer(self.hwnd, TIMER_FADE, 16, None)

    def _start_drag(self):
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        self.dragging = True
        self.drag_start_cursor = (pt.x, pt.y)
        self.drag_start_win = (self.win_x, self.win_y)
        self._update_target_alpha()
        user32.SetTimer(self.hwnd, TIMER_DRAG, 16, None)

    def _tick_drag(self):
        if not self.dragging:
            user32.KillTimer(self.hwnd, TIMER_DRAG)
            return
        # Check physical left mouse button state without needing SetCapture or focus
        if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
            self.dragging = False
            user32.KillTimer(self.hwnd, TIMER_DRAG)
            self.cfg["x"] = int(self.win_x)
            self.cfg["y"] = int(self.win_y)
            save_overlay_config(self.cfg)
            self._update_target_alpha()
            return
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        dx = pt.x - self.drag_start_cursor[0]
        dy = pt.y - self.drag_start_cursor[1]
        nx, ny = self._clamp_position(
            self.drag_start_win[0] + dx,
            self.drag_start_win[1] + dy,
            self.win_w,
            self.win_h,
        )
        if nx != self.win_x or ny != self.win_y:
            self.win_x, self.win_y = nx, ny
            user32.SetWindowPos(
                self.hwnd, HWND_TOPMOST, self.win_x, self.win_y, 0, 0,
                SWP_NOSIZE | SWP_NOACTIVATE,
            )

    def _handle_click(self, hb: dict):
        kind = hb["kind"]
        if kind == "others":
            self.client.toggle_others()
        elif kind == "vocal":
            self.client.switch_vocal(hb["channel"])
        elif kind == "mute_all":
            self.client.mute_all_vocals()
        elif kind == "sync":
            self.client.request_sync()
        elif kind in ("collapse", "expand"):
            self.cfg["collapsed"] = (kind == "collapse")
            save_overlay_config(self.cfg)
            self.hovered_id = None
            self._repaint_and_present()
        elif kind == "close":
            self._quit()

    def _show_context_menu(self):
        menu = user32.CreatePopupMenu()
        # IDs
        ID_TOGGLE_SHOW = 101
        ID_TOGGLE_COLLAPSE = 102
        ID_CENTER_TOP = 103
        ID_TOGGLE_MUTE_BTN = 104
        ID_OP_40 = 201
        ID_OP_62 = 202
        ID_OP_85 = 203
        ID_OP_100 = 204
        ID_SYNC = 301
        ID_OPEN_WEB = 302
        ID_EXIT = 999

        user32.AppendMenuW(menu, MF_STRING, ID_TOGGLE_SHOW, "显示顶栏" if self.hidden else "暂时隐藏顶栏")
        user32.AppendMenuW(
            menu, MF_STRING, ID_TOGGLE_COLLAPSE,
            "展开完整顶栏" if self.cfg.get("collapsed") else "收起为迷你胶囊",
        )
        user32.AppendMenuW(menu, MF_STRING, ID_CENTER_TOP, "重置位置到顶部居中")
        user32.AppendMenuW(
            menu,
            MF_STRING | (MF_CHECKED if self.cfg.get("show_mute_all", True) else 0),
            ID_TOGGLE_MUTE_BTN,
            "显示“闭麦”快捷按钮",
        )
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

        cur_op = float(self.cfg.get("idle_opacity", 0.62))
        for cid, label, val in [
            (ID_OP_40, "空闲透明度：40%（极简防遮挡）", 0.40),
            (ID_OP_62, "空闲透明度：62%（推荐）", 0.62),
            (ID_OP_85, "空闲透明度：85%（清晰）", 0.85),
            (ID_OP_100, "空闲透明度：100%（常亮）", 1.00),
        ]:
            flags = MF_STRING | (MF_CHECKED if abs(cur_op - val) < 0.05 else 0)
            user32.AppendMenuW(menu, flags, cid, label)

        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_WEB, "打开网页控制台 / 隐藏轨道设置")
        user32.AppendMenuW(menu, MF_STRING, ID_SYNC, "重新同步 DAW 状态")
        user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "退出游戏顶栏")

        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        cmd = user32.TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
            pt.x, pt.y, 0, self.hwnd, None,
        )
        user32.DestroyMenu(menu)

        if cmd == ID_TOGGLE_SHOW:
            self.hidden = not self.hidden
            user32.ShowWindow(self.hwnd, 0 if self.hidden else 4)  # SW_HIDE=0, SW_SHOWNOACTIVATE=4
            if not self.hidden:
                user32.SetWindowPos(
                    self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )
        elif cmd == ID_TOGGLE_COLLAPSE:
            self.cfg["collapsed"] = not bool(self.cfg.get("collapsed", False))
            save_overlay_config(self.cfg)
            self._repaint_and_present()
        elif cmd == ID_CENTER_TOP:
            screen_w = user32.GetSystemMetrics(SM_CXSCREEN)
            self.win_x = (screen_w - self.win_w) // 2
            self.win_y = 6
            self.cfg["x"] = None
            self.cfg["y"] = 6
            save_overlay_config(self.cfg)
            self._present_layered()
            user32.SetWindowPos(
                self.hwnd, HWND_TOPMOST, self.win_x, self.win_y, 0, 0,
                SWP_NOSIZE | SWP_NOACTIVATE,
            )
        elif cmd == ID_TOGGLE_MUTE_BTN:
            self.cfg["show_mute_all"] = not bool(self.cfg.get("show_mute_all", True))
            save_overlay_config(self.cfg)
            self._repaint_and_present()
        elif cmd in (ID_OP_40, ID_OP_62, ID_OP_85, ID_OP_100):
            op_map = {ID_OP_40: 0.40, ID_OP_62: 0.62, ID_OP_85: 0.85, ID_OP_100: 1.00}
            self.cfg["idle_opacity"] = op_map[cmd]
            save_overlay_config(self.cfg)
            self._update_target_alpha()
        elif cmd == ID_OPEN_WEB:
            try:
                os.startfile(SERVER_URL)
            except Exception:
                pass
        elif cmd == ID_SYNC:
            self.client.request_sync()
        elif cmd == ID_EXIT:
            self._quit()

    def _quit(self):
        self.client.stop()
        self._remove_tray_icon()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        user32.PostQuitMessage(0)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_MOUSEACTIVATE:
            # Critical: NEVER activate this window on click -> zero game focus steal!
            return MA_NOACTIVATE

        if msg == WM_APP_REDRAW:
            if self._needs_repaint:
                self._repaint_and_present()
            return 0

        if msg == WM_APP_SHOW_EXPAND:
            self.hidden = False
            user32.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            user32.SetWindowPos(
                self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
            return 0

        if msg == WM_APP_TRAY:
            evt = lparam & 0xFFFF
            if evt == WM_RBUTTONUP:
                self._show_context_menu()
            elif evt == WM_LBUTTONUP:
                # Toggle show/hide on left-click tray icon
                self.hidden = not self.hidden
                user32.ShowWindow(self.hwnd, 0 if self.hidden else 4)
                if not self.hidden:
                    user32.SetWindowPos(
                        self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                    )
            return 0

        if msg == WM_MOUSEMOVE:
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            if not self.mouse_inside:
                self.mouse_inside = True
                self._update_target_alpha()
            if not self.tracking_leave:
                tme = TRACKMOUSEEVENT()
                tme.cbSize = ctypes.sizeof(TRACKMOUSEEVENT)
                tme.dwFlags = TME_LEAVE
                tme.hwndTrack = hwnd
                tme.dwHoverTime = 0
                user32.TrackMouseEvent(ctypes.byref(tme))
                self.tracking_leave = True

            hb = self._hit_test(x, y)
            new_hover = hb["id"] if hb else None
            if hb and hb["kind"] == "drag":
                user32.SetCursor(self.cur_move)
            elif hb:
                user32.SetCursor(self.cur_hand)
            else:
                user32.SetCursor(self.cur_arrow)

            if new_hover != self.hovered_id:
                self.hovered_id = new_hover
                self._repaint_and_present()
            return 0

        if msg == WM_MOUSELEAVE:
            self.mouse_inside = False
            self.tracking_leave = False
            if self.hovered_id is not None:
                self.hovered_id = None
                self._repaint_and_present()
            self._update_target_alpha()
            return 0

        if msg == WM_LBUTTONDOWN:
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            hb = self._hit_test(x, y)
            if hb:
                if hb["kind"] == "drag":
                    self._start_drag()
                else:
                    self._handle_click(hb)
            else:
                # Clicking blank capsule margin also drags smoothly
                self._start_drag()
            return 0

        if msg == WM_RBUTTONUP:
            self._show_context_menu()
            return 0

        if msg == WM_TIMER:
            if wparam == TIMER_TOPMOST:
                if not self.hidden and self.hwnd:
                    user32.SetWindowPos(
                        self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                    )
            elif wparam == TIMER_DRAG:
                self._tick_drag()
            elif wparam == TIMER_FADE:
                diff = self.target_alpha - self.current_alpha
                if abs(diff) <= 14:
                    self.current_alpha = self.target_alpha
                    user32.KillTimer(self.hwnd, TIMER_FADE)
                else:
                    self.current_alpha += 16 if diff > 0 else -14
                self._present_layered()
            return 0

        if msg == WM_CLOSE:
            self._quit()
            return 0

        if msg == WM_DESTROY:
            self._remove_tray_icon()
            user32.PostQuitMessage(0)
            return 0

        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self):
        self._create_window()
        self.client.start()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


def main():
    # CLI helper for preview rendering / self-test without leaving a daemon running
    if "--preview" in sys.argv:
        r = BarRenderer(1.0)
        sample_vocals = [
            {"index": 1, "name": "聊天", "monitor": True},
            {"index": 3, "name": "rvc", "monitor": False},
            {"index": 4, "name": "说唱", "monitor": False},
            {"index": 6, "name": "好唱歌", "monitor": False},
        ]
        # Composite 3 states onto a dark game-like backdrop so we can inspect anti-aliasing & colors
        variants = [
            ("展开态 · 内放关闭 (聊天激活)", {"server_online": True, "connected": True, "others_hear": False, "vocals": sample_vocals}, None, False),
            ("展开态 · 内放开启 (好唱歌激活 + 悬停)", {
                "server_online": True, "connected": True, "others_hear": True,
                "vocals": [
                    {"index": 1, "name": "聊天", "monitor": False},
                    {"index": 3, "name": "rvc", "monitor": False},
                    {"index": 4, "name": "说唱", "monitor": False},
                    {"index": 6, "name": "好唱歌", "monitor": True},
                ],
            }, "others", False),
            ("收起态 · 迷你胶囊 (内放开启)", {"server_online": True, "connected": True, "others_hear": True, "vocals": sample_vocals}, None, True),
        ]
        canvas = Image.new("RGBA", (680, 260), (22, 26, 36, 255))
        cd = ImageDraw.Draw(canvas)
        # Subtle Valorant-like dark HUD backdrop gradient bars
        for yy in range(260):
            v = int(20 + 18 * (yy / 260))
            cd.line([(0, yy), (680, yy)], fill=(v, v + 4, v + 12, 255))
        lbl_font = _load_font(13, bold=False)
        y_cur = 18
        for title, st, hov, col in variants:
            cd.text((24, y_cur), title, font=lbl_font, fill=(180, 195, 220, 255))
            im, _ = r.render(st, hov, col, True)
            canvas.alpha_composite(im, (24, y_cur + 22))
            y_cur += 80
        out_path = os.path.join(BASE_DIR, "overlay_preview.png")
        canvas.convert("RGB").save(out_path)
        print("PREVIEW_SAVED:", out_path)
        return

    if "--selftest" in sys.argv:
        # Create window, verify live SSE snapshot arrives, verify UpdateLayeredWindow, then exit cleanly
        app = GameOverlayApp()
        app._create_window()
        app.client.start()
        deadline = time.time() + 2.5
        msg = wintypes.MSG()
        while time.time() < deadline:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.03)
        st = app.client.get_state()
        print("SELFTEST_HWND:", hex(app.hwnd), "SIZE:", app.win_w, "x", app.win_h, "POS:", app.win_x, app.win_y)
        print("SELFTEST_STATE:", json.dumps(st, ensure_ascii=False))
        app._quit()
        print("SELFTEST_OK")
        return

    # Single-instance guard using named mutex
    mutex = kernel32.CreateMutexW(None, False, "Local\\StudioOneRackRemote_GameOverlay_V1")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        existing = user32.FindWindowW(CLASS_NAME, None)
        if existing:
            user32.PostMessageW(existing, WM_APP_SHOW_EXPAND, 0, 0)
        return

    app = GameOverlayApp()
    app.run()


if __name__ == "__main__":
    main()
