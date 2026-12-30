"""站一下：按系统时间，在整点和半点提醒站立。

双击桌面「站一下」启动。关闭窗口会留在托盘里，右键托盘图标可以退出。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import math
import os
import queue
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import tkinter as tk
import tkinter.font as tkfont
import winreg

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WM_TRAY = 0x8000 + 21
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 0x01
NIF_ICON = 0x02
NIF_TIP = 0x04
NIF_INFO = 0x10
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_FRAMECHANGED = 0x0020
HWND_TOPMOST = wintypes.HWND(-1)
HWND_MESSAGE = wintypes.HWND(-3)
GWL_EXSTYLE = -20
ERROR_ALREADY_EXISTS = 183
MONITOR_DEFAULTTONEAREST = 2
SIT_SECONDS = 5
GRACE_SECONDS = 1.5
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "StandUpReminder"
MUTEX_NAME = "Local\\StandUpReminder"
EVENT_NAME = "Local\\StandUpReminderShow"

PAPER = "#F2F2F7"
INK = "#1C1C1E"
MUTED = "#636366"
CARD = "#FFFFFF"
LINE = "#D1D1D6"
FIELD = "#F2F2F7"
HOVER = "#EFEFF4"
PINE = "#1B4332"
PINE_TEXT = "#FFFFFF"
SWITCH_OFF = "#E5E5EA"
WARN = "#862F1C"
PLATE = "#121614"
NUMERAL = "#F5F7F4"
CAPTION = "#D2DAD4"
GOLD = "#F3D7A2"
BAR = {"prep": "#3A453F", "stand": "#E2B15C", "sit": "#F5F7F4"}
CAPTION_COLOR = {"prep": CAPTION, "stand": GOLD, "sit": CAPTION}
POSITIONS = ("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br")
POSITION_LABELS = {
    "tl": "左上", "tc": "正上", "tr": "右上",
    "ml": "正左", "mc": "正中", "mr": "正右",
    "bl": "左下", "bc": "正下", "br": "右下",
}
TEXT_COLORS = ("#F5F7F4", "#FFFFFF", "#F3D7A2", "#1C211E", "#1B4332", "#9C2F2F")

DEFAULT_CONFIG = {
    "interval_minutes": 30,
    "stand_minutes": 2,
    "prep_seconds": 10,
    "font_size": 200,
    "text_color": "#F5F7F4",
    "opacity": 100,
    "position": "mc",
    "autostart": False,
    "paused": False,
    "hint_shown": False,
    "count_date": "",
    "count_today": 0,
}


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HANDLE),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeout", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HANDLE),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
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
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


def setup_win32() -> None:
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = ctypes.c_uint
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.DestroyIcon.argtypes = [wintypes.HANDLE]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.GetDeviceCaps.restype = ctypes.c_int
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
    shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long


setup_win32()


@dataclass(frozen=True)
class Monitor:
    left: int
    top: int
    right: int
    bottom: int
    work_left: int
    work_top: int
    work_right: int
    work_bottom: int


@dataclass
class Session:
    last_anchor: datetime | None = None
    sequence: dict | None = None


def enable_dpi() -> None:
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def system_dpi() -> int:
    hdc = user32.GetDC(0)
    try:
        dpi = int(gdi32.GetDeviceCaps(hdc, 88) or 96)
    finally:
        user32.ReleaseDC(0, hdc)
    return dpi or 96


def monitor_at_cursor() -> Monitor:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    handle = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if handle and user32.GetMonitorInfoW(handle, ctypes.byref(info)):
        m, w = info.rcMonitor, info.rcWork
        return Monitor(m.left, m.top, m.right, m.bottom, w.left, w.top, w.right, w.bottom)
    width = user32.GetSystemMetrics(0)
    height = user32.GetSystemMetrics(1)
    return Monitor(0, 0, width, height, 0, 0, width, height)


def center_in(bounds: tuple[int, int, int, int], width: int, height: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = bounds
    span_w = max(1, right - left)
    span_h = max(1, bottom - top)
    width = max(1, min(int(width), span_w))
    height = max(1, min(int(height), span_h))
    x = left + (span_w - width) // 2
    y = top + (span_h - height) // 2
    return x, y, width, height


def place_overlay(area: tuple[int, int, int, int], width: int, height: int, position: str, margin: int = 36) -> tuple[int, int]:
    left, top, right, bottom = area
    row_col = position if position in POSITIONS else "mc"
    row, col = row_col[0], row_col[1]
    span_w = max(1, right - left)
    span_h = max(1, bottom - top)
    x_map = {
        "l": left + margin,
        "c": left + (span_w - width) // 2,
        "r": right - margin - width,
    }
    y_map = {
        "t": top + margin,
        "m": top + (span_h - height) // 2,
        "b": bottom - margin - height,
    }
    x = max(left, min(int(x_map[col]), max(left, right - width)))
    y = max(top, min(int(y_map[row]), max(top, bottom - height)))
    return x, y


class RectF(ctypes.Structure):
    _fields_ = [("X", ctypes.c_float), ("Y", ctypes.c_float), ("Width", ctypes.c_float), ("Height", ctypes.c_float)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_int), ("cy", ctypes.c_int)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_byte),
        ("BlendFlags", ctypes.c_byte),
        ("SourceConstantAlpha", ctypes.c_byte),
        ("AlphaFormat", ctypes.c_byte),
    ]


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", ctypes.c_uint),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", wintypes.BOOL),
        ("SuppressExternalCodecs", wintypes.BOOL),
    ]


_gdiplus = None
_gdiplus_token = None
_osd_proc = None
_osd_ready = False


def _gp(name, *args):
    status = getattr(_gdiplus, name)(*args)
    if status != 0:
        raise OSError(f"{name} {status}")


def ensure_osd() -> None:
    global _gdiplus, _gdiplus_token, _osd_proc, _osd_ready
    if _osd_ready:
        return
    _gdiplus = ctypes.WinDLL("gdiplus.dll")
    for name, args in {
        "GdiplusStartup": [ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p],
        "GdipCreateBitmapFromScan0": [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
        "GdipGetImageGraphicsContext": [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
        "GdipDeleteGraphics": [ctypes.c_void_p],
        "GdipSetTextRenderingHint": [ctypes.c_void_p, ctypes.c_int],
        "GdipSetSmoothingMode": [ctypes.c_void_p, ctypes.c_int],
        "GdipCreateSolidFill": [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)],
        "GdipDeleteBrush": [ctypes.c_void_p],
        "GdipCreateFontFamilyFromName": [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
        "GdipDeleteFontFamily": [ctypes.c_void_p],
        "GdipCreateFont": [ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
        "GdipDeleteFont": [ctypes.c_void_p],
        "GdipCreateStringFormat": [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
        "GdipSetStringFormatFlags": [ctypes.c_void_p, ctypes.c_int],
        "GdipDeleteStringFormat": [ctypes.c_void_p],
        "GdipMeasureString": [
            ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p,
            ctypes.POINTER(RectF), ctypes.c_void_p, ctypes.POINTER(RectF),
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int),
        ],
        "GdipDrawString": [
            ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p,
            ctypes.POINTER(RectF), ctypes.c_void_p, ctypes.c_void_p,
        ],
        "GdipFlush": [ctypes.c_void_p, ctypes.c_int],
        "GdipDisposeImage": [ctypes.c_void_p],
    }.items():
        fn = getattr(_gdiplus, name)
        fn.argtypes = args
        fn.restype = ctypes.c_int
    token = ctypes.c_ulong()
    startup = GdiplusStartupInput(1, None, False, False)
    _gp("GdiplusStartup", ctypes.byref(token), ctypes.byref(startup), None)
    _gdiplus_token = token
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(SIZE),
        wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
        ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
    ]
    user32.UpdateLayeredWindow.restype = wintypes.BOOL

    @_keep_proc
    def proc(hwnd, msg, wparam, lparam):
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    _osd_proc = proc
    window_class = WNDCLASSW()
    window_class.lpfnWndProc = _osd_proc
    window_class.hInstance = kernel32.GetModuleHandleW(None)
    window_class.lpszClassName = "StandUpOSD"
    atom = user32.RegisterClassW(ctypes.byref(window_class))
    if not atom and ctypes.get_last_error() not in (0, 1410):
        raise OSError(f"注册字幕窗口失败 {ctypes.get_last_error()}")
    _osd_ready = True


def _keep_proc(function):
    function._ref = WNDPROC(function)
    return function._ref


def _font_for(text: str) -> str:
    if any(ord(char) > 127 for char in text):
        return "Microsoft YaHei UI"
    return "Consolas"


def _argb(hex_color: str, alpha: int) -> int:
    red = int(hex_color[1:3], 16)
    green = int(hex_color[3:5], 16)
    blue = int(hex_color[5:7], 16)
    return (max(0, min(255, alpha)) << 24) | (red << 16) | (green << 8) | blue


def _outline_argb(hex_color: str, alpha: int) -> int:
    red = int(hex_color[1:3], 16)
    green = int(hex_color[3:5], 16)
    blue = int(hex_color[5:7], 16)
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    if luminance > 160:
        edge = (12, 16, 14)
    else:
        edge = (255, 255, 255)
    strength = max(0, min(255, int(alpha * 0.82)))
    return (strength << 24) | (edge[0] << 16) | (edge[1] << 8) | edge[2]


def render_osd(lines: list[tuple[str, int]], color: str, opacity: int) -> tuple[ctypes.c_void_p, int, int, wintypes.HDC, wintypes.HBITMAP]:
    """Draw text into a top-down premultiplied bitmap. Caller frees the DC and bitmap."""
    ensure_osd()
    alpha = max(1, min(255, int(round(255 * opacity / 100))))
    screen = user32.GetDC(0)
    scratch_dc = gdi32.CreateCompatibleDC(screen)
    info = BITMAPINFOHEADER()
    info.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    info.biWidth = 8
    info.biHeight = -8
    info.biPlanes = 1
    info.biBitCount = 32
    info.biCompression = 0
    scratch_bits = ctypes.c_void_p()
    scratch_bmp = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(scratch_bits), None, 0)
    scratch_old = gdi32.SelectObject(scratch_dc, scratch_bmp)
    image = ctypes.c_void_p()
    graphics = ctypes.c_void_p()
    _gp("GdipCreateBitmapFromScan0", 8, 8, 32, 0x000E200B, scratch_bits, ctypes.byref(image))
    _gp("GdipGetImageGraphicsContext", image, ctypes.byref(graphics))
    _gp("GdipSetTextRenderingHint", graphics, 4)
    string_format = ctypes.c_void_p()
    _gp("GdipCreateStringFormat", 0x00001000, 0, ctypes.byref(string_format))
    families = []
    fonts = []
    measured = []
    try:
        for text, px in lines:
            family = ctypes.c_void_p()
            font_name = _font_for(text)
            status = _gdiplus.GdipCreateFontFamilyFromName(font_name, None, ctypes.byref(family))
            if status != 0:
                font_name = "Segoe UI"
                _gp("GdipCreateFontFamilyFromName", font_name, None, ctypes.byref(family))
            families.append(family)
            font = ctypes.c_void_p()
            _gp("GdipCreateFont", family, float(px), 1, 2, ctypes.byref(font))
            fonts.append(font)
            layout = RectF(0, 0, 8000, 2000)
            bounds = RectF()
            fitted = ctypes.c_int()
            count = ctypes.c_int()
            _gp(
                "GdipMeasureString", graphics, text, -1, font, ctypes.byref(layout),
                string_format, ctypes.byref(bounds), ctypes.byref(fitted), ctypes.byref(count),
            )
            measured.append((text, font, max(1, int(math.ceil(bounds.Width))), max(1, int(math.ceil(bounds.Height)))))
    finally:
        _gdiplus.GdipDeleteGraphics(graphics)
        _gdiplus.GdipDisposeImage(image)
        gdi32.SelectObject(scratch_dc, scratch_old)
        gdi32.DeleteObject(scratch_bmp)
        gdi32.DeleteDC(scratch_dc)

    pad = 8
    gap = 6 if len(measured) > 1 else 0
    width = pad * 2 + max(item[2] for item in measured)
    height = pad * 2 + gap * (len(measured) - 1) + sum(item[3] for item in measured)
    info = BITMAPINFOHEADER()
    info.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    info.biWidth = width
    info.biHeight = -height
    info.biPlanes = 1
    info.biBitCount = 32
    info.biCompression = 0
    info.biSizeImage = width * height * 4
    bits = ctypes.c_void_p()
    bitmap = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
    user32.ReleaseDC(0, screen)
    if not bitmap or not bits:
        raise OSError("创建字幕位图失败")
    ctypes.memset(bits, 0, width * height * 4)
    image = ctypes.c_void_p()
    graphics = ctypes.c_void_p()
    _gp("GdipCreateBitmapFromScan0", width, height, width * 4, 0x000E200B, bits, ctypes.byref(image))
    _gp("GdipGetImageGraphicsContext", image, ctypes.byref(graphics))
    _gp("GdipSetTextRenderingHint", graphics, 4)
    _gp("GdipSetSmoothingMode", graphics, 4)
    brushes = []
    try:
        fill = ctypes.c_void_p()
        edge = ctypes.c_void_p()
        _gp("GdipCreateSolidFill", _argb(color, alpha), ctypes.byref(fill))
        _gp("GdipCreateSolidFill", _outline_argb(color, alpha), ctypes.byref(edge))
        brushes.extend((fill, edge))
        y = float(pad)
        for text, font, text_w, text_h in measured:
            x = float(pad + (width - pad * 2 - text_w) // 2)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
                rect = RectF(x + dx, y + dy, float(text_w), float(text_h))
                _gp("GdipDrawString", graphics, text, -1, font, ctypes.byref(rect), string_format, edge)
            rect = RectF(x, y, float(text_w), float(text_h))
            _gp("GdipDrawString", graphics, text, -1, font, ctypes.byref(rect), string_format, fill)
            y += text_h + gap
        _gp("GdipFlush", graphics, 0)
    finally:
        for brush in brushes:
            _gdiplus.GdipDeleteBrush(brush)
        _gdiplus.GdipDeleteGraphics(graphics)
        _gdiplus.GdipDisposeImage(image)
        _gdiplus.GdipDeleteStringFormat(string_format)
        for font in fonts:
            _gdiplus.GdipDeleteFont(font)
        for family in families:
            _gdiplus.GdipDeleteFontFamily(family)
    screen = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(screen)
    user32.ReleaseDC(0, screen)
    gdi32.SelectObject(mem, bitmap)
    return bits, width, height, mem, bitmap


def free_osd_bitmap(mem, bitmap) -> None:
    if mem:
        gdi32.DeleteDC(mem)
    if bitmap:
        gdi32.DeleteObject(bitmap)


class Osd:
    def __init__(self) -> None:
        self.hwnd = 0
        self.visible = False
        self._mem = None
        self._bitmap = None
        self._last = None

    def show(self, lines, color: str, opacity: int, position: str, monitor: Monitor, factor: float = 1.0) -> None:
        shown = [(text, px) for text, px in lines if str(text).strip()]
        if not shown:
            self.hide()
            return
        self._last = (shown, color, opacity, position, monitor)
        strength = max(1, min(100, int(round(opacity * factor))))
        bits, width, height, mem, bitmap = render_osd(shown, color, strength)
        try:
            self._present(bits, width, height, mem, bitmap, position, monitor)
        except Exception:
            free_osd_bitmap(mem, bitmap)
            raise

    def fade(self, factor: float) -> None:
        if not self._last:
            return
        lines, color, opacity, position, monitor = self._last
        self.show(lines, color, opacity, position, monitor, factor)

    def _present(self, bits, width, height, mem, bitmap, position, monitor) -> None:
        ensure_osd()
        if not self.hwnd:
            handle = user32.CreateWindowExW(
                WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST,
                "StandUpOSD", "", 0x80000000,
                0, 0, width, height, None, None, kernel32.GetModuleHandleW(None), None,
            )
            self.hwnd = int(ctypes.cast(handle, ctypes.c_void_p).value or 0)
            if not self.hwnd:
                raise OSError(f"创建字幕窗口失败 {ctypes.get_last_error()}")
        area = (monitor.work_left, monitor.work_top, monitor.work_right, monitor.work_bottom)
        x, y = place_overlay(area, width, height, position)
        dest = wintypes.POINT(x, y)
        src = wintypes.POINT(0, 0)
        size = SIZE(width, height)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        ok = user32.UpdateLayeredWindow(
            wintypes.HWND(self.hwnd), None, ctypes.byref(dest), ctypes.byref(size),
            mem, ctypes.byref(src), 0, ctypes.byref(blend), 2,
        )
        if not ok:
            raise OSError(f"更新字幕失败 {ctypes.get_last_error()}")
        user32.ShowWindow(wintypes.HWND(self.hwnd), 4)
        self.visible = True
        previous_mem, previous_bitmap = self._mem, self._bitmap
        self._mem, self._bitmap = mem, bitmap
        free_osd_bitmap(previous_mem, previous_bitmap)
        del bits

    def hide(self) -> None:
        self.visible = False
        if self.hwnd:
            user32.ShowWindow(wintypes.HWND(self.hwnd), 0)
        free_osd_bitmap(self._mem, self._bitmap)
        self._mem = None
        self._bitmap = None

    def close(self) -> None:
        self.hide()
        if self.hwnd:
            user32.DestroyWindow(wintypes.HWND(self.hwnd))
            self.hwnd = 0


def clamp_int(value, low: int, high: int, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, number))


def parse_color(value, fallback: str = "#F5F7F4") -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text[0] == "#":
        try:
            int(text[1:], 16)
        except ValueError:
            return fallback
        return "#" + text[1:].upper()
    return fallback


def clamp_config(cfg: dict) -> dict:
    cfg["interval_minutes"] = clamp_int(cfg.get("interval_minutes"), 1, 180, 30)
    cfg["stand_minutes"] = clamp_int(cfg.get("stand_minutes"), 1, 20, 2)
    max_prep = max(0, cfg["interval_minutes"] * 60 - 5)
    cfg["prep_seconds"] = clamp_int(cfg.get("prep_seconds"), 0, min(90, max_prep), 10)
    cfg["font_size"] = clamp_int(cfg.get("font_size"), 32, 420, 200)
    cfg["text_color"] = parse_color(cfg.get("text_color"))
    cfg["opacity"] = clamp_int(cfg.get("opacity"), 10, 100, 100)
    cfg["position"] = cfg.get("position") if cfg.get("position") in POSITIONS else "mc"
    cfg["autostart"] = bool(cfg.get("autostart"))
    cfg["paused"] = bool(cfg.get("paused"))
    cfg["hint_shown"] = bool(cfg.get("hint_shown"))
    cfg["count_date"] = str(cfg.get("count_date") or "")
    cfg["count_today"] = max(0, clamp_int(cfg.get("count_today"), 0, 100000, 0))
    return cfg


def daily_count(interval_minutes: int) -> int:
    step = int(interval_minutes) * 60
    if step <= 0:
        return 0
    return math.ceil(86400 / step)


def remain_seconds(until: datetime, now: datetime) -> int:
    delta = (until - now).total_seconds()
    if delta <= 1e-6:
        return 0
    return max(1, math.ceil(delta - 1e-6))


def format_clock(seconds: int) -> str:
    seconds = max(0, int(seconds))
    minutes, secs = divmod(seconds, 60)
    return f"{minutes}:{secs:02d}"


def phase_at(now: datetime, anchor: datetime, prep: int, stand: int, sit: int):
    prep_start = anchor - timedelta(seconds=prep)
    stand_end = anchor + timedelta(seconds=stand)
    sit_end = stand_end + timedelta(seconds=sit)
    if now < prep_start:
        return None
    if now < anchor:
        return ("prep", remain_seconds(anchor, now))
    if now < stand_end:
        return ("stand", remain_seconds(stand_end, now))
    if now < sit_end:
        return ("sit", remain_seconds(sit_end, now))
    return ("done", 0)


def trigger_anchor(now: datetime, interval_minutes: int, prep_seconds: int, last_anchor: datetime | None):
    step = int(interval_minutes) * 60
    prep = max(0, int(prep_seconds))
    if step <= 0:
        return None
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    secs = (now - day0).total_seconds()
    k = math.floor(secs / step)
    grace = timedelta(seconds=GRACE_SECONDS)
    prep_delta = timedelta(seconds=prep)
    for idx in (k - 1, k, k + 1):
        anchor = day0 + timedelta(seconds=idx * step)
        if last_anchor is not None and abs((anchor - last_anchor).total_seconds()) < 0.5:
            continue
        if anchor - prep_delta <= now <= anchor + grace:
            return anchor
    return None


def future_anchors(now: datetime, interval_minutes: int, count: int = 3) -> list[datetime]:
    step = int(interval_minutes) * 60
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    secs = (now - day0).total_seconds()
    k = math.floor(secs / step) + 1
    return [day0 + timedelta(seconds=(k + i) * step) for i in range(count)]


def _note_stand(seq: dict, phase_name: str):
    if phase_name == "stand" and not seq.get("seen_stand"):
        seq["seen_stand"] = True
        if seq.get("scheduled"):
            return seq["anchor"]
    return None


def step_reminder(now, state: Session, interval, prep, stand, sit, paused=False):
    """Advance the schedule. Return the anchor when a scheduled stand just began."""
    if paused and state.sequence and state.sequence.get("scheduled"):
        state.sequence = None
    new_stand = None
    seq = state.sequence
    if seq is not None:
        phase = phase_at(now, seq["anchor"], seq["prep"], seq["stand"], seq["sit"])
        jumped = phase is None and now < seq["anchor"] - timedelta(seconds=seq["prep"] + 2)
        if jumped or (phase is not None and phase[0] == "done"):
            state.sequence = None
        elif phase is not None:
            new_stand = _note_stand(seq, phase[0])
    if not paused:
        anchor = trigger_anchor(now, interval, prep, state.last_anchor)
        if anchor is not None:
            state.last_anchor = anchor
            if state.sequence is None:
                seq = {
                    "anchor": anchor,
                    "prep": int(prep),
                    "stand": int(stand),
                    "sit": int(sit),
                    "scheduled": True,
                    "seen_stand": False,
                }
                state.sequence = seq
                phase = phase_at(now, anchor, prep, stand, sit)
                if phase is None or phase[0] == "done":
                    state.sequence = None
                elif phase[0] == "stand":
                    new_stand = _note_stand(seq, "stand")
    return new_stand


def interval_copy(interval: int, upcoming: list[datetime]) -> str:
    count = daily_count(interval)
    times = "、".join(item.strftime("%H:%M") for item in upcoming)
    if interval == 30:
        head = "每个整点和半点"
    elif interval == 60:
        head = "每个整点"
    elif 0 < interval < 60 and 60 % interval == 0:
        head = f"每 {interval} 分钟，对齐整点"
    else:
        head = "从当天 0 点对齐"
    return f"{head}，每天 {count} 次。\n下几次 {times}。"


def overlap_copy(interval: int, stand_minutes: int, prep: int) -> str:
    if stand_minutes * 60 + prep + SIT_SECONDS >= interval * 60:
        return "这一轮比间隔更长，上一次还没结束时，下一次会跳过。"
    return ""


def roll_count(cfg: dict, today) -> bool:
    day = today.isoformat()
    if cfg.get("count_date") != day:
        cfg["count_date"] = day
        cfg["count_today"] = 0
        return True
    return False


def bump_count(cfg: dict, anchor: datetime) -> None:
    day = anchor.date().isoformat()
    if cfg.get("count_date") != day:
        cfg["count_date"] = day
        cfg["count_today"] = 0
    cfg["count_today"] = int(cfg.get("count_today") or 0) + 1


def config_dir() -> Path:
    root = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(root) / "StandUp"


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config(path: Path | None = None) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    file_path = path or config_path()
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return clamp_config(cfg)
    if isinstance(data, dict):
        for key in DEFAULT_CONFIG:
            if key in data:
                cfg[key] = data[key]
    return clamp_config(cfg)


def save_config(cfg: dict, path: Path | None = None) -> None:
    file_path = path or config_path()
    file_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = file_path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(clamp_config(dict(cfg)), ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(file_path)


def log_line(text: str) -> None:
    try:
        path = config_dir() / "stand.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 200_000:
            kept = path.read_text(encoding="utf-8", errors="replace")[-100_000:]
            path.write_text(kept, encoding="utf-8")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
    except OSError:
        pass


def log_exception(context: str) -> None:
    log_line(context + " " + traceback.format_exc().replace("\n", " | "))


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def script_path() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve()
    return Path(__file__).resolve()


def pythonw_path() -> Path:
    current = Path(sys.executable)
    sibling = current.with_name("pythonw.exe")
    if sibling.exists():
        return sibling
    return current


def format_launch(program: Path, script: Path, tray: bool, frozen: bool) -> str:
    flag = " --tray" if tray else ""
    if frozen:
        return f'"{script}"{flag}'
    return f'"{program}" "{script}"{flag}'


def launch_command(tray: bool) -> str:
    if is_frozen():
        return format_launch(script_path(), script_path(), tray, True)
    return format_launch(pythonw_path(), script_path(), tray, False)


def autostart_is_ours() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE) as key:
            value, _ = winreg.QueryValueEx(key, RUN_NAME)
    except OSError:
        return False
    return str(script_path()).lower() in str(value).lower()


def set_autostart(enabled: bool) -> str | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, launch_command(True))
            else:
                try:
                    current, _ = winreg.QueryValueEx(key, RUN_NAME)
                except OSError:
                    current = ""
                if str(script_path()).lower() in str(current).lower():
                    winreg.DeleteValue(key, RUN_NAME)
        return None
    except OSError as exc:
        return str(exc)


def _in_round_rect(px: float, py: float, radius: float = 0.22) -> bool:
    cx = min(max(px, radius), 1 - radius)
    cy = min(max(py, radius), 1 - radius)
    return (px - cx) ** 2 + (py - cy) ** 2 <= radius * radius


def _in_circle(px: float, py: float, cx: float, cy: float, radius: float) -> bool:
    return (px - cx) ** 2 + (py - cy) ** 2 <= radius * radius


def sample_icon(px: float, py: float, bg: tuple[int, int, int], fg: tuple[int, int, int]):
    if not _in_round_rect(px, py):
        return (0, 0, 0, 0)
    if _in_circle(px, py, 0.50, 0.30, 0.095):
        return (*fg, 255)
    if 0.405 <= px <= 0.595 and 0.41 <= py <= 0.64:
        return (*fg, 255)
    if 0.66 <= py <= 0.84 and (0.405 <= px <= 0.475 or 0.525 <= px <= 0.595):
        return (*fg, 255)
    return (*bg, 255)


def render_icon_bgra(size: int, bg: tuple[int, int, int], fg: tuple[int, int, int]) -> bytes:
    samples = 4
    raw = bytearray(size * size * 4)
    for y in range(size):
        for x in range(size):
            red = green = blue = alpha = 0
            for sy in range(samples):
                for sx in range(samples):
                    px = (x + (sx + 0.5) / samples) / size
                    py = (y + (sy + 0.5) / samples) / size
                    cr, cg, cb, ca = sample_icon(px, py, bg, fg)
                    blue += cb
                    green += cg
                    red += cr
                    alpha += ca
            count = samples * samples
            offset = (y * size + x) * 4
            raw[offset:offset + 4] = bytes((blue // count, green // count, red // count, alpha // count))
    row = size * 4
    flipped = bytearray()
    for y in range(size - 1, -1, -1):
        flipped += raw[y * row:(y + 1) * row]
    return bytes(flipped)


def _dib_32(size: int, bottom_up: bytes) -> bytes:
    mask_row = ((size + 31) // 32) * 4
    mask = bytes(mask_row * size)
    header = struct_dib(size, len(bottom_up) + len(mask))
    return header + bottom_up + mask


def struct_dib(size: int, image_size: int) -> bytes:
    import struct
    return struct.pack("<IIIHHIIIIII", 40, size, size * 2, 1, 32, 0, image_size, 0, 0, 0, 0)


def build_ico(path: Path, bg: tuple[int, int, int], fg: tuple[int, int, int]) -> None:
    import struct
    images = []
    for size in (16, 32, 48):
        images.append((size, _dib_32(size, render_icon_bgra(size, bg, fg))))
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = []
    blobs = []
    for size, blob in images:
        entries.append(struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)
        blobs.append(blob)
    path.write_bytes(header + b"".join(entries) + b"".join(blobs))


def build_icons() -> tuple[Path, Path]:
    folder = script_path().parent
    active = folder / "tray.ico"
    paused = folder / "tray-paused.ico"
    build_ico(active, (27, 67, 50), (244, 247, 244))
    build_ico(paused, (138, 143, 140), (244, 241, 234))
    return active, paused


def load_icon(path: Path):
    return user32.LoadImageW(None, str(path), 1, 0, 0, 0x0010)


def acquire_instance():
    event = kernel32.CreateEventW(None, False, False, EVENT_NAME)
    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.SetEvent(event)
        return None
    return mutex, event


def rel_luminance(hex_color: str) -> float:
    def channel(value: int) -> float:
        s = value / 255
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4
    red, green, blue = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def contrast_ratio(a: str, b: str) -> float:
    left, right = rel_luminance(a), rel_luminance(b)
    lighter, darker = max(left, right), min(left, right)
    return (lighter + 0.05) / (darker + 0.05)


def phase_text(phase: str, remain: int) -> str:
    if phase == "prep":
        return str(remain)
    if phase == "stand":
        return format_clock(remain)
    return "请坐下"


def phase_caption(phase: str) -> str:
    return {"prep": "即将站立", "stand": "请站立", "sit": "请坐下"}.get(phase, "")


class ScrollArea(tk.Frame):
    """Vertical scroll region. The bar appears only when the content is taller than the view."""

    def __init__(self, master):
        super().__init__(master, bg=PAPER)
        self.wrap_labels: list[tk.Label] = []
        self.canvas = tk.Canvas(self, bg=PAPER, highlightthickness=0, bd=0, height=40, takefocus=0)
        self.bar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.inner = tk.Frame(self.canvas, bg=PAPER)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self._bar_on = False
        self._syncing = False
        self.inner.bind("<Configure>", lambda _event: self.sync())
        self.canvas.bind("<Configure>", self._on_canvas)

    def _on_canvas(self, event) -> None:
        self.canvas.itemconfigure(self._win, width=max(1, event.width))
        wrap = max(180, event.width - 28)
        for label in self.wrap_labels:
            try:
                label.configure(wraplength=wrap)
            except tk.TclError:
                pass
        self.sync()

    def sync(self) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            box = self.canvas.bbox("all") or (0, 0, 0, 0)
            self.canvas.configure(scrollregion=box)
            first, last = self.canvas.yview()
            need = (last - first) < 0.995
            if need != self._bar_on:
                self._bar_on = need
                if need:
                    self.bar.pack(side="right", fill="y")
                else:
                    self.bar.pack_forget()
                    self.canvas.yview_moveto(0)
        finally:
            self._syncing = False

    def scroll_by(self, steps: int) -> None:
        if steps:
            self.canvas.yview_scroll(steps, "units")


class Switch(tk.Canvas):
    """On/off switch. The knob sits left when off and right when on, so state is not color alone."""

    def __init__(self, master, variable: tk.BooleanVar, command, bg: str):
        super().__init__(
            master, width=52, height=32, bg=bg, highlightthickness=0, bd=0,
            cursor="hand2", takefocus=1,
        )
        self.variable = variable
        self.command = command
        self.bind("<Button-1>", self._toggle)
        self.bind("<Return>", self._toggle)
        self.bind("<space>", self._toggle)
        self.variable.trace_add("write", lambda *_args: self.redraw())
        self.redraw()

    def _toggle(self, _event=None):
        self.variable.set(not bool(self.variable.get()))
        if self.command:
            self.command()
        return "break"

    def redraw(self) -> None:
        self.delete("all")
        on = bool(self.variable.get())
        track = PINE if on else SWITCH_OFF
        self.create_oval(1, 4, 27, 28, fill=track, outline=track)
        self.create_oval(25, 4, 51, 28, fill=track, outline=track)
        self.create_rectangle(14, 4, 38, 28, fill=track, outline=track)
        knob = 28 if on else 3
        self.create_oval(knob, 6, knob + 20, 26, fill=CARD, outline="")


class Chevron(tk.Canvas):
    """Trailing disclosure mark. Closed points right, open points down."""

    def __init__(self, master, bg: str):
        super().__init__(master, width=16, height=22, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._open = False
        self._draw()

    def set_open(self, opened: bool) -> None:
        self._open = opened
        self._draw()

    def set_bg(self, bg: str) -> None:
        self.configure(bg=bg)
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        if self._open:
            self.create_line(2, 8, 8, 14, 14, 8, fill=MUTED, width=1.6, capstyle="round", joinstyle="round")
        else:
            self.create_line(5, 4, 11, 11, 5, 18, fill=MUTED, width=1.6, capstyle="round", joinstyle="round")


class Disclosure(tk.Frame):
    """Inset settings group. The chevron sits on the trailing edge, like a settings row."""

    def __init__(self, master, title: str, ui_font: str, on_toggle):
        super().__init__(master, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        self._title = title
        self._open = False
        self._summary = ""
        self._fitting_summary = False
        self._on_toggle = on_toggle
        self.header = tk.Frame(self, bg=CARD, cursor="hand2")
        self.header.pack(fill="x")
        self.chevron = Chevron(self.header, CARD)
        self.chevron.pack(side="right", padx=(10, 14))
        self.summary = tk.Label(
            self.header, text="", font=(ui_font, 11), bg=CARD, fg=MUTED, anchor="e", cursor="hand2",
        )
        self.summary.pack(side="right", padx=(8, 0))
        self.header.bind("<Configure>", self._on_header_configure)
        self.button = tk.Button(
            self.header, text=title, command=self.toggle, anchor="w",
            font=(ui_font, 14), bg=CARD, fg=INK, activebackground=HOVER, activeforeground=INK,
            relief="flat", bd=0, overrelief="flat", cursor="hand2", highlightthickness=0,
            padx=14, pady=10,
        )
        self.button.pack(side="left", fill="x", expand=True)
        self.body = tk.Frame(self, bg=CARD)
        self.rule = tk.Frame(self, bg=LINE, height=1)
        for widget in (self.summary, self.chevron, self.header):
            widget.bind("<Button-1>", lambda _event: self.toggle())
        for widget in (self.header, self.button, self.summary, self.chevron):
            widget.bind("<Enter>", lambda _event: self._hover(True))
            widget.bind("<Leave>", self._leave)

    def set_summary(self, text: str) -> None:
        self._summary = text
        self._fit_summary()

    def _on_header_configure(self, event) -> None:
        if event.widget is self.header:
            self._fit_summary()

    def _fit_summary(self) -> None:
        """Keep the trailing summary inside the row. Truncate instead of painting over the chevron."""
        if self._fitting_summary:
            return
        self._fitting_summary = True
        try:
            if self._open or not self._summary:
                self.summary.configure(text="")
                return
            width = self.header.winfo_width()
            if width < 80:
                self.summary.configure(text=self._summary)
                return
            spare = width - self.button.winfo_reqwidth() - self.chevron.winfo_reqwidth() - 48
            text = self._summary
            self.summary.configure(text=text)
            self.summary.update_idletasks()
            if spare >= 36 and self.summary.winfo_reqwidth() <= spare:
                return
            if spare < 36:
                self.summary.configure(text="")
                return
            while text:
                text = text[:-1].rstrip(" ·")
                shown = (text + "…") if text else ""
                self.summary.configure(text=shown)
                self.summary.update_idletasks()
                if not shown or self.summary.winfo_reqwidth() <= spare:
                    return
            self.summary.configure(text="")
        finally:
            self._fitting_summary = False

    def toggle(self) -> None:
        self._open = not self._open
        if self._open:
            self.rule.pack(fill="x", padx=14)
            self.body.pack(fill="x", pady=(2, 6))
            self.chevron.set_open(True)
            self.summary.configure(text="")
        else:
            self.body.pack_forget()
            self.rule.pack_forget()
            self.chevron.set_open(False)
            self._fit_summary()
        self._hover(False)
        if self._on_toggle:
            self._on_toggle()

    def _hover(self, on: bool) -> None:
        bg = HOVER if on else CARD
        self.header.configure(bg=bg)
        self.button.configure(bg=bg)
        self.summary.configure(bg=bg)
        self.chevron.set_bg(bg)

    def _leave(self, _event) -> None:
        x, y = self.header.winfo_pointerxy()
        target = self.header.winfo_containing(x, y)
        if target is not None and str(target).startswith(str(self.header)):
            return
        self._hover(False)


class Stepper(tk.Frame):
    def __init__(self, master, variable, on_delta, on_commit, number_font, ui_font):
        super().__init__(master, bg=CARD)
        track = tk.Frame(self, bg=FIELD, highlightthickness=1, highlightbackground=LINE)
        track.pack()
        button_style = dict(
            font=(ui_font, 14), bg=FIELD, fg=INK, activebackground=HOVER, activeforeground=INK,
            relief="flat", bd=0, width=2, cursor="hand2", highlightthickness=0,
        )
        tk.Button(track, text="−", command=lambda: on_delta(-1), **button_style).pack(side="left", ipady=2)
        self.entry = tk.Entry(
            track, textvariable=variable, width=4, justify="center", font=(number_font, 14),
            bg=FIELD, fg=INK, insertbackground=INK, relief="flat", highlightthickness=1,
            highlightbackground=FIELD, highlightcolor=PINE,
        )
        self.entry.pack(side="left", ipady=3)
        tk.Button(track, text="+", command=lambda: on_delta(1), **button_style).pack(side="left", ipady=2)
        validate = (self.register(self._validate), "%P")
        self.entry.configure(validate="key", validatecommand=validate)
        self.entry.bind("<Return>", lambda _event: on_commit())
        self.entry.bind("<FocusOut>", lambda _event: on_commit())
        self.entry.bind("<MouseWheel>", lambda event: self._wheel(event, on_delta))
        self.entry.bind("<FocusIn>", lambda _event: self.entry.selection_range(0, "end"))

    @staticmethod
    def _validate(value: str) -> bool:
        return value == "" or (value.isdigit() and len(value) <= 3)

    @staticmethod
    def _wheel(event, on_delta):
        on_delta(1 if event.delta > 0 else -1)
        return "break"


class App:
    def __init__(self, start_in_tray: bool = False, smoke_path: Path | None = None):
        self.start_in_tray = start_in_tray
        self.smoke_path = smoke_path
        self.cfg = load_config()
        self.state = Session()
        self.closing = False
        self._in_hide = False
        self._placed = False
        self.fading = False
        self.osd = None
        self.overlay_key = None
        self._fitting = False
        self._user_resized = False
        self._programmed = (0, 0)
        self._wrap_labels: list[tk.Label] = []
        self.tray_added = False
        self.tray_queue: queue.Queue = queue.Queue()
        self._tray_post_seen = False
        self._last_tip = ""
        self._icon_is_paused = None
        if smoke_path is None:
            self._handles = acquire_instance()
            if self._handles is None:
                raise SystemExit(0)
            self._mutex, self._event = self._handles
        else:
            self._mutex, self._event = None, None
        active_icon, paused_icon = build_icons()
        self.icon_path = active_icon
        self.paused_icon_path = paused_icon
        self.hicon = load_icon(active_icon)
        self.hicon_paused = load_icon(paused_icon)
        try:
            shell32.SetCurrentProcessExplicitAppUserModelID("StandUp.Reminder")
        except Exception:
            pass
        self.root = tk.Tk()
        self.root.withdraw()
        self.dpi, self.scaling = self._apply_scaling()
        self.ui_font = self._choose_font(("Microsoft YaHei UI", "Segoe UI"), "TkDefaultFont")
        self.num_font = self._choose_font(("Consolas", "Bahnschrift"), "TkFixedFont")
        self.root.title("站一下")
        self.root.configure(bg=PAPER)
        try:
            self.root.iconbitmap(str(active_icon))
        except tk.TclError:
            pass
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.root.bind("<Escape>", lambda _event: self.hide_to_tray())
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.update_idletasks()
        self.msg_hwnd = None
        self._tray_ready = threading.Event()
        self.tray_thread = threading.Thread(target=self._tray_main, name="standup-tray", daemon=True)
        self.tray_thread.start()
        self._tray_ready.wait(3)
        self._sync_autostart()
        log_line("启动 " + ("托盘" if start_in_tray else "窗口"))

    def _apply_scaling(self):
        dpi = system_dpi()
        try:
            current = float(self.root.tk.call("tk", "scaling"))
        except tk.TclError:
            return dpi, 1.0
        expected = dpi / 72.0
        if current < expected - 0.25:
            self.root.tk.call("tk", "scaling", expected)
            current = expected
        return dpi, current

    @staticmethod
    def _choose_font(candidates: tuple[str, ...], fallback: str) -> str:
        have = set(tkfont.families())
        for name in candidates:
            if name in have:
                return name
        return fallback

    def _build(self) -> None:
        self.interval_var = tk.StringVar(value=str(self.cfg["interval_minutes"]))
        self.stand_var = tk.StringVar(value=str(self.cfg["stand_minutes"]))
        self.prep_var = tk.StringVar(value=str(self.cfg["prep_seconds"]))
        self.font_var = tk.StringVar(value=str(self.cfg["font_size"]))
        self.opacity_var = tk.StringVar(value=str(self.cfg["opacity"]))
        self.color_var = tk.StringVar(value=self.cfg["text_color"])
        self.position_var = tk.StringVar(value=self.cfg["position"])
        self.paused_var = tk.BooleanVar(value=bool(self.cfg["paused"]))
        self.autostart_var = tk.BooleanVar(value=bool(self.cfg["autostart"]))
        self._color_buttons = {}
        self._position_buttons = {}
        self.root.resizable(True, True)
        self.root.minsize(440, 320)
        outer = tk.Frame(self.root, bg=PAPER)
        outer.pack(fill="both", expand=True)
        head = tk.Frame(outer, bg=PAPER, padx=20, pady=12)
        head.pack(fill="x")
        tk.Label(head, text="站一下", font=(self.ui_font, 17, "bold"), bg=PAPER, fg=INK).pack(side="left")
        self.clock = tk.Label(head, text="00:00:00", font=(self.num_font, 13), bg=PAPER, fg=MUTED)
        self.clock.pack(side="right")
        card = tk.Frame(
            outer, bg=CARD, padx=16, pady=14,
            highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE,
        )
        card.pack(fill="x", padx=16)
        self.state_label = tk.Label(card, text="等待", font=(self.ui_font, 12), bg=CARD, fg=MUTED)
        self.state_label.pack()
        self.big = tk.Label(card, text="--:--", font=(self.num_font, 36), bg=CARD, fg=INK)
        self.big.pack(pady=(2, 0))
        self.meta = tk.Label(card, text="", font=(self.ui_font, 12), bg=CARD, fg=MUTED)
        self.meta.pack(pady=(2, 0))
        self.scroll = ScrollArea(outer)
        self.scroll.pack(fill="both", expand=True, padx=16, pady=(12, 6))
        self.scroll.wrap_labels = self._wrap_labels
        self.time_group = Disclosure(self.scroll.inner, "时间", self.ui_font, self._on_groups_changed)
        self.time_group.pack(fill="x", pady=(0, 10))
        self.text_group = Disclosure(self.scroll.inner, "文字", self.ui_font, self._on_groups_changed)
        self.text_group.pack(fill="x")
        self._section(self.time_group.body, "提醒间隔", self.interval_var, self._delta_interval, "分钟", "interval_hint")
        self._section(self.time_group.body, "站立时长", self.stand_var, self._delta_stand, "分钟", "stand_hint")
        self._section(self.time_group.body, "提醒前倒数", self.prep_var, self._delta_prep, "秒", "prep_hint")
        self._section(self.text_group.body, "字体大小", self.font_var, self._delta_font, "像素")
        self._section(self.text_group.body, "不透明度", self.opacity_var, self._delta_opacity, "%")
        self._color_row(self.text_group.body)
        self._position_pad(self.text_group.body)
        self.warning = tk.Label(
            self.scroll.inner, text="", font=(self.ui_font, 12), bg=PAPER, fg=WARN,
            anchor="w", justify="left",
        )
        self.warning.pack(fill="x", padx=2, pady=(10, 0))
        self._wrap_labels.append(self.warning)
        footer = tk.Frame(outer, bg=PAPER, padx=16, pady=10)
        footer.pack(fill="x")
        toggles = tk.Frame(footer, bg=CARD, highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE)
        toggles.pack(fill="x", pady=(0, 10))
        toggles.columnconfigure(0, weight=1, uniform="switch")
        toggles.columnconfigure(2, weight=1, uniform="switch")
        self._switch_cell(toggles, "暂停提醒", self.paused_var, self.on_pause).grid(
            row=0, column=0, sticky="nsew", padx=(12, 8), pady=8,
        )
        tk.Frame(toggles, bg=LINE, width=1).grid(row=0, column=1, sticky="ns", pady=10)
        self._switch_cell(toggles, "开机时自动启动", self.autostart_var, self.on_autostart).grid(
            row=0, column=2, sticky="nsew", padx=(8, 12), pady=8,
        )
        actions = tk.Frame(footer, bg=PAPER)
        actions.pack(fill="x")
        actions.columnconfigure(0, weight=1)
        actions.columnconfigure(1, weight=1)
        self.action_btn = tk.Button(
            actions, text="预览一次", command=self.on_preview_or_skip, font=(self.ui_font, 13),
            bg=CARD, fg=INK, activebackground=HOVER, activeforeground=INK, relief="flat", bd=0,
            cursor="hand2", highlightthickness=1, highlightbackground=LINE, highlightcolor=PINE,
        )
        self.action_btn.grid(row=0, column=0, sticky="ew", padx=(0, 8), ipady=8)
        hide_btn = tk.Button(
            actions, text="收进托盘", command=self.hide_to_tray, font=(self.ui_font, 13),
            bg=PINE, fg=PINE_TEXT, activebackground="#163728", activeforeground=PINE_TEXT,
            relief="flat", bd=0, cursor="hand2", highlightthickness=0,
        )
        hide_btn.grid(row=0, column=1, sticky="ew", ipady=8)
        tk.Button(
            footer, text="退出", command=self.quit_app, font=(self.ui_font, 12),
            bg=PAPER, fg=MUTED, activebackground=PAPER, activeforeground=INK, relief="flat",
            bd=0, cursor="hand2", highlightthickness=0,
        ).pack(fill="x", pady=(6, 0), ipady=4)
        self.stand_hint.configure(text="结束后屏幕显示「请坐下」，再消失。")
        self.prep_hint.configure(text="到点前先显示倒数。填 0 就直接计时站立。")
        self._paint_choices()
        self.refresh_hints()
        self.root.bind("<Configure>", self._on_root_configure)
        self.root.bind_all("<MouseWheel>", self._on_wheel)
        self.root.bind("<Prior>", lambda event: self._on_page(event, -1))
        self.root.bind("<Next>", lambda event: self._on_page(event, 1))
        self._flatten_buttons()

    def _flatten_buttons(self) -> None:
        """Windows visual styles ignore Button colors. Clear the theme so the palette shows."""
        try:
            theme = ctypes.WinDLL("uxtheme")
            theme.SetWindowTheme.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
            theme.SetWindowTheme.restype = ctypes.c_int
        except Exception:
            return

        def walk(widget) -> None:
            for child in widget.winfo_children():
                if isinstance(child, tk.Button):
                    try:
                        theme.SetWindowTheme(wintypes.HWND(int(child.winfo_id())), "", "")
                    except Exception:
                        pass
                walk(child)

        walk(self.root)

    def _hairline(self, parent) -> None:
        if parent.winfo_children():
            tk.Frame(parent, bg=LINE, height=1).pack(fill="x", padx=14)

    def _switch_cell(self, parent, text, variable, command):
        cell = tk.Frame(parent, bg=CARD)
        tk.Label(cell, text=text, font=(self.ui_font, 12), bg=CARD, fg=INK).pack(side="left")
        Switch(cell, variable, command, CARD).pack(side="right")
        return cell

    def _section(self, parent, title, variable, on_delta, unit, hint_name=None) -> None:
        self._hairline(parent)
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=14, pady=(10, 6))
        tk.Label(row, text=title, font=(self.ui_font, 13), bg=CARD, fg=INK).pack(side="left")
        right = tk.Frame(row, bg=CARD)
        right.pack(side="right")
        Stepper(right, variable, on_delta, self.apply_entries, self.num_font, self.ui_font).pack(side="left")
        tk.Label(right, text=unit, font=(self.ui_font, 12), bg=CARD, fg=MUTED).pack(side="left", padx=(8, 0))
        if hint_name:
            hint = tk.Label(
                parent, text="", font=(self.ui_font, 11), bg=CARD, fg=MUTED,
                anchor="w", justify="left", wraplength=360,
            )
            hint.pack(fill="x", padx=14, pady=(0, 8))
            setattr(self, hint_name, hint)
            self._wrap_labels.append(hint)

    def _color_row(self, parent) -> None:
        self._hairline(parent)
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=14, pady=(10, 8))
        tk.Label(row, text="文字颜色", font=(self.ui_font, 13), bg=CARD, fg=INK).pack(side="left")
        chips = tk.Frame(row, bg=CARD)
        chips.pack(side="right")
        for color in TEXT_COLORS:
            button = tk.Button(
                chips, text="", width=1, command=lambda value=color: self._set_color(value),
                bg=color, activebackground=color, relief="flat", bd=0, cursor="hand2",
                highlightthickness=1, font=(self.ui_font, 9, "bold"),
            )
            button.pack(side="left", padx=2, ipadx=5, ipady=3)
            self._color_buttons[color] = button
        entry = tk.Entry(
            chips, textvariable=self.color_var, width=7, justify="center", font=(self.num_font, 11),
            bg=FIELD, fg=INK, insertbackground=INK, relief="flat", highlightthickness=1,
            highlightbackground=LINE, highlightcolor=PINE,
        )
        entry.pack(side="left", padx=(6, 0), ipady=2)
        entry.bind("<Return>", lambda _event: self.apply_entries())
        entry.bind("<FocusOut>", lambda _event: self.apply_entries())

    def _position_pad(self, parent) -> None:
        self._hairline(parent)
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(row, text="显示位置", font=(self.ui_font, 13), bg=CARD, fg=INK).pack(side="left", anchor="n", pady=4)
        note = tk.Label(
            parent, text="只显示文字，底色透明，后面的窗口可以照常点击。",
            font=(self.ui_font, 11), bg=CARD, fg=MUTED, anchor="w", justify="left", wraplength=360,
        )
        note.pack(fill="x", padx=14, pady=(2, 8))
        self._wrap_labels.append(note)
        grid = tk.Frame(row, bg=CARD)
        grid.pack(side="right")
        for index, key in enumerate(POSITIONS):
            button = tk.Button(
                grid, text=POSITION_LABELS[key], command=lambda value=key: self._set_position(value),
                font=(self.ui_font, 11), width=4, relief="flat", bd=0, cursor="hand2",
                highlightthickness=1,
            )
            button.grid(row=index // 3, column=index % 3, padx=2, pady=2, ipady=1)
            self._position_buttons[key] = button

    def _paint_choices(self) -> None:
        chosen = self.cfg["text_color"].upper()
        for color, button in self._color_buttons.items():
            selected = color.upper() == chosen
            mark = INK if rel_luminance(color) > 0.45 else PINE_TEXT
            button.configure(
                text="✓" if selected else "",
                fg=mark,
                highlightbackground=PINE if selected else LINE,
                highlightthickness=2 if selected else 1,
            )
        for key, button in self._position_buttons.items():
            selected = key == self.cfg["position"]
            button.configure(
                bg=PINE if selected else FIELD,
                fg=PINE_TEXT if selected else INK,
                activebackground=PINE if selected else CARD,
                activeforeground=PINE_TEXT if selected else INK,
                highlightbackground=PINE if selected else LINE,
            )

    def _set_color(self, color: str) -> None:
        self.color_var.set(color)
        self.apply_entries()

    def _set_position(self, position: str) -> None:
        self.position_var.set(position)
        self.apply_entries()

    def _read(self, variable, low, high, fallback) -> int:
        try:
            value = int(str(variable.get()).strip())
        except ValueError:
            return fallback
        return max(low, min(high, value))

    def apply_entries(self) -> None:
        self.cfg["interval_minutes"] = self._read(self.interval_var, 1, 180, self.cfg["interval_minutes"])
        self.cfg["stand_minutes"] = self._read(self.stand_var, 1, 20, self.cfg["stand_minutes"])
        self.cfg["prep_seconds"] = self._read(self.prep_var, 0, 90, self.cfg["prep_seconds"])
        self.cfg["font_size"] = self._read(self.font_var, 32, 420, self.cfg["font_size"])
        self.cfg["opacity"] = self._read(self.opacity_var, 10, 100, self.cfg["opacity"])
        self.cfg["text_color"] = self.color_var.get()
        self.cfg["position"] = self.position_var.get()
        clamp_config(self.cfg)
        self.sync_entries()
        self.save()
        self._paint_choices()
        self.overlay_key = None
        self.refresh_hints()

    def sync_entries(self) -> None:
        self.interval_var.set(str(self.cfg["interval_minutes"]))
        self.stand_var.set(str(self.cfg["stand_minutes"]))
        self.prep_var.set(str(self.cfg["prep_seconds"]))
        self.font_var.set(str(self.cfg["font_size"]))
        self.opacity_var.set(str(self.cfg["opacity"]))
        self.color_var.set(self.cfg["text_color"])
        self.position_var.set(self.cfg["position"])

    def _delta_interval(self, delta: int) -> None:
        self.apply_entries()
        self.cfg["interval_minutes"] = clamp_int(self.cfg["interval_minutes"] + delta, 1, 180, 30)
        clamp_config(self.cfg)
        self.sync_entries()
        self.save()
        self.overlay_key = None
        self.refresh_hints()

    def _delta_stand(self, delta: int) -> None:
        self.apply_entries()
        self.cfg["stand_minutes"] = clamp_int(self.cfg["stand_minutes"] + delta, 1, 20, 2)
        clamp_config(self.cfg)
        self.sync_entries()
        self.save()
        self.overlay_key = None
        self.refresh_hints()

    def _delta_prep(self, delta: int) -> None:
        self.apply_entries()
        self.cfg["prep_seconds"] = clamp_int(self.cfg["prep_seconds"] + delta, 0, 90, 10)
        clamp_config(self.cfg)
        self.sync_entries()
        self.save()
        self.overlay_key = None
        self.refresh_hints()

    def _delta_font(self, delta: int) -> None:
        self.apply_entries()
        self.cfg["font_size"] = clamp_int(self.cfg["font_size"] + delta * 8, 32, 420, 200)
        clamp_config(self.cfg)
        self.sync_entries()
        self.save()
        self.overlay_key = None
        self.refresh_hints()

    def _delta_opacity(self, delta: int) -> None:
        self.apply_entries()
        self.cfg["opacity"] = clamp_int(self.cfg["opacity"] + delta * 5, 10, 100, 100)
        clamp_config(self.cfg)
        self.sync_entries()
        self.save()
        self.overlay_key = None
        self.refresh_hints()

    def refresh_hints(self) -> None:
        upcoming = future_anchors(datetime.now(), self.cfg["interval_minutes"], 3)
        self.interval_hint.configure(text=interval_copy(self.cfg["interval_minutes"], upcoming))
        self.warning.configure(text=overlap_copy(
            self.cfg["interval_minutes"], self.cfg["stand_minutes"], self.cfg["prep_seconds"],
        ))
        self.time_group.set_summary(
            f"每 {self.cfg['interval_minutes']} 分钟 · 站 {self.cfg['stand_minutes']} 分钟 · 倒数 {self.cfg['prep_seconds']} 秒"
        )
        place = POSITION_LABELS.get(self.cfg["position"], "正中")
        self.text_group.set_summary(
            f"{self.cfg['font_size']} 像素 · {self.cfg['opacity']}% · {place}"
        )

    def save(self) -> None:
        if self.smoke_path is not None:
            return
        try:
            save_config(self.cfg)
        except OSError as exc:
            log_line(f"保存设置失败 {exc}")

    def _sync_autostart(self) -> None:
        if self.smoke_path is not None:
            return
        installed = autostart_is_ours()
        want = bool(self.cfg["autostart"])
        if installed == want:
            return
        error = set_autostart(want)
        if error:
            self.cfg["autostart"] = installed
            self.autostart_var.set(installed)
            self.warning.configure(text="没能写入开机启动：" + error)
            log_line("开机启动失败 " + error)

    def on_autostart(self) -> None:
        enabled = bool(self.autostart_var.get())
        error = set_autostart(enabled)
        if error:
            self.autostart_var.set(not enabled)
            self.warning.configure(text="没能写入开机启动：" + error)
            log_line("开机启动失败 " + error)
            return
        self.cfg["autostart"] = enabled
        self.save()
        if not overlap_copy(self.cfg["interval_minutes"], self.cfg["stand_minutes"], self.cfg["prep_seconds"]):
            self.warning.configure(text="")

    def on_pause(self) -> None:
        self.cfg["paused"] = bool(self.paused_var.get())
        self.save()
        if self.cfg["paused"] and self.state.sequence and self.state.sequence.get("scheduled"):
            self.state.sequence = None
            self.close_overlay()
        self.update_tray_icon(force=True)
        self.refresh(datetime.now())

    def on_preview_or_skip(self) -> None:
        if self.state.sequence:
            self.skip()
        else:
            self.start_preview()

    def start_preview(self, prep=None, stand=None, sit=None) -> None:
        if self.state.sequence:
            return
        prep = self.cfg["prep_seconds"] if prep is None else int(prep)
        stand = self.cfg["stand_minutes"] * 60 if stand is None else int(stand)
        sit = SIT_SECONDS if sit is None else int(sit)
        now = datetime.now()
        self.state.sequence = {
            "anchor": now + timedelta(seconds=prep),
            "prep": prep,
            "stand": stand,
            "sit": sit,
            "scheduled": False,
            "seen_stand": False,
        }
        self.refresh(now)

    def skip(self) -> None:
        seq = self.state.sequence
        if seq and seq.get("scheduled"):
            self.state.last_anchor = seq["anchor"]
        self.state.sequence = None
        self.close_overlay()
        self.refresh(datetime.now())

    def _create_message_window(self):
        self._wndproc_ref = WNDPROC(self._wndproc)
        self._wndclass = WNDCLASSW()
        self._wndclass.lpfnWndProc = self._wndproc_ref
        self._wndclass.hInstance = kernel32.GetModuleHandleW(None)
        self._wndclass.lpszClassName = "StandUpReminderMsg"
        atom = user32.RegisterClassW(ctypes.byref(self._wndclass))
        if not atom and ctypes.get_last_error() not in (0, 1410):
            log_line(f"注册托盘窗口失败 {ctypes.get_last_error()}")
        hwnd = user32.CreateWindowExW(
            WS_EX_TOOLWINDOW, "StandUpReminderMsg", "standup", 0x80000000,
            0, 0, 0, 0, None, None, self._wndclass.hInstance, None,
        )
        if not hwnd:
            log_line(f"创建托盘窗口失败 {ctypes.get_last_error()}")
        return hwnd

    def _tray_main(self) -> None:
        try:
            self.msg_hwnd = self._create_message_window()
            self._install_tray()
        except Exception:
            log_exception("托盘")
        finally:
            self._tray_ready.set()
        if not self.msg_hwnd:
            return
        message = MSG()
        while not self.closing:
            result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
            if result <= 0:
                break
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == 0x0010:
                user32.PostQuitMessage(0)
                return 0
            if msg == WM_TRAY:
                self._tray_post_seen = True
                mouse = int(lparam) & 0xFFFFFFFF
                if mouse in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.tray_queue.put(("mouse", mouse))
                elif mouse in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    command = self._popup_menu()
                    if command:
                        self.tray_queue.put(("cmd", command))
                return 0
        except Exception:
            log_exception("托盘消息")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _drain_tray(self) -> None:
        while True:
            try:
                kind, value = self.tray_queue.get_nowait()
            except queue.Empty:
                return
            if kind == "mouse":
                self.show_window()
            elif kind == "cmd":
                self._dispatch_menu(value)

    def _install_tray(self) -> None:
        if not self.msg_hwnd or not self.hicon:
            log_line("托盘图标未创建")
            return
        nid = self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP, self.tip_text(datetime.now()), self.hicon)
        self.tray_added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        if not self.tray_added:
            log_line(f"添加托盘图标失败 {ctypes.get_last_error()}")
        self._icon_is_paused = False

    def _nid(self, flags, tip, icon, info=None, title=None):
        nid = NOTIFYICONDATA()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATA)
        nid.hWnd = self.msg_hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAY
        if icon:
            nid.hIcon = icon
        if tip is not None:
            nid.szTip = tip[:127]
        if info is not None:
            nid.szInfo = info[:255]
            nid.szInfoTitle = (title or "")[:63]
            nid.dwInfoFlags = 1
        return nid

    def update_tray_icon(self, force: bool = False) -> None:
        paused = bool(self.cfg["paused"])
        if not force and paused == self._icon_is_paused:
            return
        icon = self.hicon_paused if paused else self.hicon
        if self.tray_added and icon:
            nid = self._nid(NIF_ICON, None, icon)
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        self._icon_is_paused = paused

    def update_tip(self, text: str) -> None:
        if text == self._last_tip or not self.tray_added:
            return
        self._last_tip = text
        nid = self._nid(NIF_TIP, text, None)
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def balloon(self, title: str, text: str) -> None:
        if not self.tray_added:
            return
        nid = self._nid(NIF_INFO, None, None, info=text, title=title)
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def tip_text(self, now: datetime) -> str:
        if self.cfg["paused"]:
            return "站一下 — 已暂停"
        seq = self.state.sequence
        if seq:
            phase = phase_at(now, seq["anchor"], seq["prep"], seq["stand"], seq["sit"])
            if phase and phase[0] == "prep":
                return f"站一下 — 即将站立 {phase[1]}"
            if phase and phase[0] == "stand":
                return f"站一下 — 请站立 {format_clock(phase[1])}"
            if phase and phase[0] == "sit":
                return "站一下 — 请坐下"
        nxt = future_anchors(now, self.cfg["interval_minutes"], 1)[0]
        return f"站一下 — 下一次 {nxt:%H:%M}"

    def _popup_menu(self) -> int:
        if not self.msg_hwnd:
            return
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, 1, "打开")
        user32.AppendMenuW(menu, MF_STRING, 2, "跳过本次" if self.state.sequence else "预览一次")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        pause_flags = MF_STRING | (MF_CHECKED if self.cfg["paused"] else 0)
        start_flags = MF_STRING | (MF_CHECKED if self.cfg["autostart"] else 0)
        user32.AppendMenuW(menu, pause_flags, 3, "暂停提醒")
        user32.AppendMenuW(menu, start_flags, 4, "开机时自动启动")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, 5, "退出")
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.msg_hwnd)
        cmd = user32.TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
            int(pt.x), int(pt.y), 0, self.msg_hwnd, None,
        )
        user32.PostMessageW(self.msg_hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)
        return int(cmd)

    def _dispatch_menu(self, cmd: int) -> None:
        if cmd == 1:
            self.show_window()
        elif cmd == 2:
            self.on_preview_or_skip()
        elif cmd == 3:
            self.paused_var.set(not bool(self.paused_var.get()))
            self.on_pause()
        elif cmd == 4:
            self.autostart_var.set(not bool(self.autostart_var.get()))
            self.on_autostart()
        elif cmd == 5:
            self.quit_app()

    def remove_tray(self) -> None:
        if not self.tray_added or not self.msg_hwnd:
            return
        nid = self._nid(0, None, None)
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        self.tray_added = False

    def _on_unmap(self, event) -> None:
        if event.widget is self.root and not self.closing and not self._in_hide:
            self.root.after(50, self._hide_if_iconic)

    def _hide_if_iconic(self) -> None:
        try:
            if self.root.state() == "iconic":
                self.hide_to_tray()
        except tk.TclError:
            pass

    def _on_groups_changed(self) -> None:
        if self._user_resized:
            self.root.after_idle(self.scroll.sync)
            return
        self.root.after_idle(self._layout_window)

    def _on_root_configure(self, event) -> None:
        if event.widget is not self.root or self._fitting or not self._placed:
            return
        width, height = self._programmed
        if abs(event.width - width) > 16 or abs(event.height - height) > 16:
            self._user_resized = True

    def _on_wheel(self, event) -> str | None:
        if self.closing:
            return None
        widget = event.widget
        node = widget
        while node is not None:
            if isinstance(node, Stepper):
                return None
            node = getattr(node, "master", None)
        delta = int(getattr(event, "delta", 0) or 0)
        if delta:
            self.scroll.scroll_by(-3 if delta > 0 else 3)
        return "break"

    def _on_page(self, event, direction: int):
        if self.closing or isinstance(self.root.focus_get(), tk.Entry):
            return None
        self.scroll.canvas.yview_scroll(direction, "pages")
        return "break"

    def _layout_window(self) -> None:
        self._fitting = True
        try:
            self.root.update_idletasks()
            inner = max(40, self.scroll.inner.winfo_reqheight())
            mon = monitor_at_cursor()
            work_h = max(480, mon.work_bottom - mon.work_top)
            max_total = min(820, work_h - 80)
            canvas_req = max(1, int(self.scroll.canvas.cget("height")))
            chrome = max(1, self.root.winfo_reqheight() - canvas_req)
            canvas_h = inner
            total = chrome + canvas_h
            if total > max_total:
                canvas_h = max(120, max_total - chrome)
                total = chrome + canvas_h
            width = max(460, self.root.winfo_reqwidth(), self.scroll.inner.winfo_reqwidth() + 36)
            width = min(width, max(460, mon.work_right - mon.work_left - 48))
            self.scroll.canvas.configure(height=canvas_h)
            self.root.update_idletasks()
            if not self._placed:
                x, y, width, total = center_in(
                    (mon.work_left, mon.work_top, mon.work_right, mon.work_bottom),
                    width, total,
                )
            else:
                x, y = self.root.winfo_x(), self.root.winfo_y()
            if y + total > mon.work_bottom - 8:
                y = max(mon.work_top, mon.work_bottom - total - 8)
            self._programmed = (width, total)
            self.root.geometry(f"{width}x{total}+{x}+{y}")
            self.root.minsize(440, min(total, chrome + 150))
            # The height request must stay small, or shrinking the window clips the buttons
            # instead of scrolling the list.
            self.scroll.canvas.configure(height=100)
        finally:
            self._fitting = False
        self.scroll.sync()

    def center_main(self) -> None:
        self._layout_window()

    def show_window(self) -> None:
        if not self._placed:
            self.center_main()
            self._placed = True
        self.root.deiconify()
        try:
            self.root.state("normal")
        except tk.TclError:
            pass
        self.root.lift()
        hwnd = wintypes.HWND(int(self.root.winfo_id()))
        user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)

    def hide_to_tray(self) -> None:
        if self._in_hide or self.closing:
            return
        self._in_hide = True
        try:
            self.apply_entries()
            self.root.withdraw()
            self.maybe_hint()
        finally:
            self._in_hide = False

    def maybe_hint(self) -> None:
        if self.smoke_path is not None or self.cfg.get("hint_shown"):
            return
        self.cfg["hint_shown"] = True
        self.save()
        self.balloon("站一下在运行", "到点时屏幕上会提醒你站一会儿。右键托盘图标可以退出。")

    def quit_app(self) -> None:
        if self.closing:
            return
        self.closing = True
        log_line("退出")
        self.close_overlay()
        if self.osd is not None:
            self.osd.close()
            self.osd = None
        self.remove_tray()
        if self.msg_hwnd:
            user32.PostMessageW(self.msg_hwnd, 0x0010, 0, 0)
        self.root.destroy()

    def close_overlay(self) -> None:
        self.fading = False
        self.overlay_key = None
        if self.osd is not None:
            self.osd.hide()

    def begin_fade(self) -> None:
        if self.fading or self.osd is None or not self.osd.visible:
            return
        self.fading = True
        self._fade_step(0)

    def _fade_step(self, index: int) -> None:
        if self.closing or self.osd is None or not self.osd.visible:
            self.fading = False
            return
        if self.state.sequence is not None:
            self.fading = False
            self.overlay_key = None
            return
        steps = 10
        if index >= steps:
            self.close_overlay()
            return
        try:
            self.osd.fade(1 - index / steps)
        except Exception:
            log_exception("字幕淡出")
            self.close_overlay()
            return
        self.root.after(32, lambda i=index: self._fade_step(i + 1))

    def _overlay_hwnd(self):
        if self.osd is None or not self.osd.visible or not self.osd.hwnd:
            return None
        return wintypes.HWND(self.osd.hwnd)

    def show_phase(self, phase: str, remain: int, seq: dict) -> None:
        text = phase_text(phase, remain)
        caption = "" if phase == "sit" else phase_caption(phase)
        style = (self.cfg["font_size"], self.cfg["text_color"], self.cfg["opacity"], self.cfg["position"])
        key = (phase, text, caption, style)
        if key == self.overlay_key and self.osd is not None and self.osd.visible:
            return
        self.overlay_key = key
        self.fading = False
        size = int(self.cfg["font_size"])
        lines = []
        if caption:
            lines.append((caption, max(18, int(size * 0.22))))
        lines.append((text, size))
        try:
            if self.osd is None:
                self.osd = Osd()
            self.osd.show(
                lines, self.cfg["text_color"], int(self.cfg["opacity"]),
                self.cfg["position"], monitor_at_cursor(),
            )
        except Exception:
            log_exception("字幕")
            self.overlay_key = None

    def card_model(self, now: datetime):
        daily = daily_count(self.cfg["interval_minutes"])
        meta = f"今天 {int(self.cfg.get('count_today') or 0)} 次 · 每天 {daily} 次"
        if self.cfg["paused"] and not (self.state.sequence and not self.state.sequence.get("scheduled")):
            nxt = future_anchors(now, self.cfg["interval_minutes"], 1)[0]
            return "已暂停", nxt.strftime("%H:%M"), meta, True
        seq = self.state.sequence
        if seq:
            phase = phase_at(now, seq["anchor"], seq["prep"], seq["stand"], seq["sit"])
            if phase and phase[0] == "prep":
                return "即将站立", str(phase[1]), meta, False
            if phase and phase[0] == "stand":
                return "站立中", format_clock(phase[1]), meta, False
            if phase and phase[0] == "sit":
                return "请坐下", "坐下", meta, False
        nxt = future_anchors(now, self.cfg["interval_minutes"], 1)[0]
        return "等待", nxt.strftime("%H:%M"), meta, False

    def refresh(self, now: datetime) -> None:
        clock = now.strftime("%H:%M:%S")
        if self.clock.cget("text") != clock:
            self.clock.configure(text=clock)
        state, big, meta, paused = self.card_model(now)
        if self.state_label.cget("text") != state:
            self.state_label.configure(text=state)
        numeral = bool(big) and (big[0].isdigit() or big[0] == "-")
        font = (self.num_font, 36) if numeral else (self.ui_font, 22, "bold")
        if self.big.cget("text") != big or str(self.big.cget("font")) != str(font):
            self.big.configure(text=big, font=font, fg=MUTED if paused else INK)
        if self.meta.cget("text") != meta:
            self.meta.configure(text=meta)
        action = "跳过本次" if self.state.sequence else "预览一次"
        if self.action_btn.cget("text") != action:
            self.action_btn.configure(text=action)
        seq = self.state.sequence
        if seq is None:
            if self.osd is not None and self.osd.visible and not self.fading:
                self.begin_fade()
        else:
            phase = phase_at(now, seq["anchor"], seq["prep"], seq["stand"], seq["sit"])
            if phase and phase[0] != "done":
                self.show_phase(phase[0], phase[1], seq)
            elif self.osd is not None and self.osd.visible and not self.fading:
                self.begin_fade()
        self.update_tip(self.tip_text(now))
        self.update_tray_icon()

    def tick(self) -> None:
        if self.closing:
            return
        try:
            self._drain_tray()
            if self.smoke_path is not None and Path(str(self.smoke_path) + ".quit").exists():
                self.quit_app()
                return
            now = datetime.now()
            if self._event and kernel32.WaitForSingleObject(self._event, 0) == 0:
                self.show_window()
            if roll_count(self.cfg, now.date()):
                self.save()
            anchor = step_reminder(
                now, self.state, self.cfg["interval_minutes"], self.cfg["prep_seconds"],
                self.cfg["stand_minutes"] * 60, SIT_SECONDS, paused=bool(self.cfg["paused"]),
            )
            if anchor is not None:
                bump_count(self.cfg, anchor)
                self.save()
                log_line(f"站立 {anchor:%Y-%m-%d %H:%M}")
            try:
                if self.root.state() == "iconic":
                    self.hide_to_tray()
            except tk.TclError:
                pass
            self.refresh(now)
            if self.smoke_path is not None and not getattr(self, "_smoke_written", False):
                shown = False
                try:
                    shown = self.root.state() == "normal"
                except tk.TclError:
                    shown = False
                self._smoke_tray_show = shown and self._tray_post_seen
                if not shown:
                    self.show_window()
                self._write_smoke()
        except Exception:
            log_exception("tick")
        if not self.closing:
            self.root.after(200, self.tick)

    def _write_smoke(self) -> None:
        self._smoke_written = True
        overlay = self._overlay_hwnd()
        style = 0
        rect = None
        if overlay:
            style = int(user32.GetWindowLongPtrW(overlay, GWL_EXSTYLE) or 0) & 0xFFFFFFFF
            box = wintypes.RECT()
            user32.GetWindowRect(overlay, ctypes.byref(box))
            rect = [box.left, box.top, box.right, box.bottom]
        payload = {
            "dpi": self.dpi,
            "scaling": self.scaling,
            "tray": self.tray_added,
            "tray_message": self._tray_post_seen,
            "tray_show": getattr(self, "_smoke_tray_show", False),
            "main_state": self.root.state(),
            "main_hwnd": int(self.root.winfo_id()),
            "overlay_hwnd": int(self.osd.hwnd) if self.osd is not None and self.osd.visible else 0,
            "overlay_rect": rect,
            "exstyle": style,
            "click_through": bool(style & WS_EX_TRANSPARENT) and bool(style & WS_EX_NOACTIVATE),
            "req": [self.root.winfo_width(), self.root.winfo_height()],
            "phase": None if not self.state.sequence else phase_caption("prep"),
        }
        Path(self.smoke_path).write_text(json.dumps(payload), encoding="utf-8")

    def run(self) -> None:
        self.refresh(datetime.now())
        if self.smoke_path is not None and self.msg_hwnd:
            self._tray_post_seen = False
            user32.PostMessageW(self.msg_hwnd, WM_TRAY, 0, WM_LBUTTONUP)
            time.sleep(0.2)
            self._drain_tray()
            self._smoke_tray_show = self._tray_post_seen and self.root.state() == "normal"
            if self.root.state() != "normal":
                self.show_window()
        elif self.start_in_tray:
            self.maybe_hint()
        else:
            self.show_window()
        self.root.after(100, self.tick)
        self.root.mainloop()
        log_line("结束")


def run_self_test() -> bool:
    fails = []

    def check(condition, message) -> None:
        if not condition:
            fails.append(message)

    day = datetime(2026, 12, 30)
    got = []
    state = Session()
    cursor = day
    end = day + timedelta(days=1)
    while cursor < end:
        anchor = step_reminder(cursor, state, 30, 10, 120, SIT_SECONDS)
        if anchor is not None:
            got.append(anchor)
        cursor += timedelta(seconds=1)
    expected = [datetime(2026, 12, 30, hour, minute) for hour in range(24) for minute in (0, 30)]
    check(got == expected, f"30 分钟应正好 48 次，实际 {len(got)}，首 {got[:2]} 尾 {got[-2:]}")
    check(daily_count(30) == 48, "daily_count(30)")
    check(daily_count(60) == 24, "daily_count(60)")
    check(daily_count(15) == 96, "daily_count(15)")
    check(daily_count(45) == 32, "daily_count(45)")

    got45 = []
    state = Session()
    cursor = datetime(2026, 1, 1)
    while cursor < datetime(2026, 1, 2):
        anchor = step_reminder(cursor, state, 45, 10, 120, SIT_SECONDS)
        if anchor is not None:
            got45.append(anchor)
        cursor += timedelta(seconds=1)
    check(len(got45) == 32, f"45 分钟应为 32 次，实际 {len(got45)}")
    check(got45[:3] == [datetime(2026, 1, 1, 0, 0), datetime(2026, 1, 1, 0, 45), datetime(2026, 1, 1, 1, 30)], f"45 分钟对齐 {got45[:3]}")

    late = []
    state = Session()
    cursor = datetime(2026, 12, 30, 10, 5, 0)
    while cursor < end:
        anchor = step_reminder(cursor, state, 30, 10, 120, SIT_SECONDS)
        if anchor is not None:
            late.append(anchor)
        cursor += timedelta(seconds=1)
    check(len(late) == 27 and late[0] == datetime(2026, 12, 30, 10, 30) and late[-1] == datetime(2026, 12, 30, 23, 30), f"迟到不补提醒 {late[:1]} {len(late)}")

    state = Session()
    now = datetime(2026, 12, 30, 10, 0, 0)
    calls = [step_reminder(now, state, 30, 10, 120, SIT_SECONDS) for _ in range(5)]
    check(calls[0] == now and calls[1:] == [None, None, None, None], f"同一秒不重复计数 {calls}")

    state = Session()
    prep_at = datetime(2026, 12, 30, 9, 59, 50)
    check(step_reminder(prep_at, state, 30, 10, 120, SIT_SECONDS) is None, "倒数开始时还不是站立")
    check(state.sequence and state.sequence["anchor"] == datetime(2026, 12, 30, 10, 0), "倒数对准 10:00")
    check(step_reminder(datetime(2026, 12, 30, 10, 0), state, 30, 10, 120, SIT_SECONDS) == datetime(2026, 12, 30, 10, 0), "整点进入站立")

    state = Session()
    check(step_reminder(datetime(2026, 12, 30, 10, 5), state, 30, 10, 120, SIT_SECONDS) is None, "过点 5 分钟不补")
    check(state.sequence is None, "过点不应留下一轮")

    anchor = datetime(2026, 6, 1, 10, 0, 0)
    check(phase_at(anchor - timedelta(seconds=10), anchor, 10, 120, 5) == ("prep", 10), "prep 10")
    check(phase_at(anchor - timedelta(seconds=1), anchor, 10, 120, 5) == ("prep", 1), "prep 1")
    check(phase_at(anchor, anchor, 10, 120, 5) == ("stand", 120), "stand 120")
    check(phase_at(anchor + timedelta(seconds=119), anchor, 10, 120, 5) == ("stand", 1), "stand 1")
    check(phase_at(anchor + timedelta(seconds=120), anchor, 10, 120, 5)[0] == "sit", "sit")
    check(phase_at(anchor + timedelta(seconds=125), anchor, 10, 120, 5) == ("done", 0), "done")
    check(format_clock(120) == "2:00" and format_clock(9) == "0:09", "format")

    state = Session()
    check(step_reminder(datetime(2026, 12, 30, 10, 0), state, 30, 10, 120, SIT_SECONDS, paused=True) is None, "暂停不触发")
    state = Session()
    step_reminder(datetime(2026, 12, 30, 10, 0), state, 30, 10, 120, SIT_SECONDS)
    step_reminder(datetime(2026, 12, 30, 10, 0, 1), state, 30, 10, 120, SIT_SECONDS, paused=True)
    check(state.sequence is None, "暂停会停下正在进行的整点提醒")

    crowded = []
    state = Session()
    cursor = datetime(2026, 1, 1)
    while cursor < datetime(2026, 1, 1, 0, 20):
        anchor = step_reminder(cursor, state, 1, 0, 120, SIT_SECONDS)
        if anchor is not None:
            crowded.append(anchor)
        cursor += timedelta(seconds=1)
    check(crowded[:3] == [datetime(2026, 1, 1, 0, 0), datetime(2026, 1, 1, 0, 3), datetime(2026, 1, 1, 0, 6)], f"重叠会跳过 {crowded[:4]}")

    cfg = dict(DEFAULT_CONFIG)
    roll_count(cfg, datetime(2026, 12, 30).date())
    for item in expected:
        bump_count(cfg, item)
    check(cfg["count_today"] == 48 and cfg["count_date"] == "2026-12-30", f"计数 {cfg['count_today']}")
    check(roll_count(cfg, datetime(2026, 12, 31).date()) and cfg["count_today"] == 0, "跨天清零")

    text = interval_copy(30, [datetime(2026, 12, 30, 15, 0), datetime(2026, 12, 30, 15, 30), datetime(2026, 12, 30, 16, 0)])
    check("48" in text and "整点" in text and "15:00" in text, text)
    check(overlap_copy(1, 2, 10) != "", "短间隔应提示重叠")
    check(overlap_copy(30, 2, 10) == "", "默认间隔不应提示重叠")

    x, y, width, height = center_in((0, 0, 1920, 1080), 800, 400)
    check(x + width / 2 == 960 and y + height / 2 == 540, f"主屏居中 {x, y, width, height}")
    x, y, width, height = center_in((-1920, 0, 0, 1080), 800, 400)
    check(x == -1920 + (1920 - 800) // 2 and y == (1080 - 400) // 2, f"副屏居中 {x, y}")
    check(place_overlay((0, 0, 1920, 1080), 200, 80, "mc") == (860, 500), "字幕居中")
    check(place_overlay((0, 0, 1920, 1080), 200, 80, "br") == (1684, 964), "字幕右下")
    check(place_overlay((0, 0, 1920, 1080), 200, 80, "nope") == (860, 500), "未知位置回正中")

    pairs = [
        (INK, PAPER), (MUTED, PAPER), (INK, CARD), (MUTED, CARD),
        (PINE_TEXT, PINE), (NUMERAL, PLATE), (CAPTION, PLATE), (GOLD, PLATE), (WARN, PAPER),
    ]
    for fore, back in pairs:
        ratio = contrast_ratio(fore, back)
        check(ratio >= 4.5, f"对比度 {fore} on {back} = {ratio:.2f}")

    corner = sample_icon(0.01, 0.01, (27, 67, 50), (244, 247, 244))
    body = sample_icon(0.50, 0.52, (27, 67, 50), (244, 247, 244))
    check(corner[3] == 0, "图标圆角外透明")
    check(body[0:3] == (244, 247, 244) and body[3] == 255, f"图标身体 {body}")

    temp_icon = Path(os.environ.get("TEMP", ".")) / "standup-selftest.ico"
    build_ico(temp_icon, (27, 67, 50), (244, 247, 244))
    data = temp_icon.read_bytes()
    check(data[:4] == b"\x00\x00\x01\x00", "ico 文件头")
    handle = load_icon(temp_icon)
    check(bool(handle), "LoadImage 读取图标")
    if handle:
        user32.DestroyIcon(handle)
    temp_icon.unlink(missing_ok=True)

    temp_cfg = Path(os.environ.get("TEMP", ".")) / "standup-selftest-config.json"
    sample = clamp_config({"interval_minutes": 30, "stand_minutes": 2, "prep_seconds": 10, "autostart": False, "paused": False, "hint_shown": False, "count_date": "", "count_today": 0})
    save_config(sample, temp_cfg)
    loaded = load_config(temp_cfg)
    check(loaded["interval_minutes"] == 30 and loaded["stand_minutes"] == 2 and loaded["prep_seconds"] == 10, f"配置往返 {loaded}")
    check(loaded["font_size"] == 200 and loaded["opacity"] == 100 and loaded["position"] == "mc" and loaded["text_color"] == "#F5F7F4", f"字幕默认 {loaded}")
    wild = clamp_config({"interval_minutes": 999, "stand_minutes": 0, "prep_seconds": 500, "font_size": 9, "opacity": 1, "text_color": "red", "position": "middle", "autostart": False, "paused": False, "hint_shown": False, "count_date": "", "count_today": 0})
    check(wild["interval_minutes"] == 180 and wild["stand_minutes"] == 1 and wild["prep_seconds"] <= 90, f"越界设置 {wild}")
    check(wild["font_size"] == 32 and wild["opacity"] == 10 and wild["text_color"] == "#F5F7F4" and wild["position"] == "mc", f"字幕越界 {wild}")
    bits, narrow, _height, mem, bitmap = render_osd([("10", 80)], "#F5F7F4", 100)
    raw = ctypes.string_at(bits, narrow * _height * 4)
    free_osd_bitmap(mem, bitmap)
    check(raw[3] == 0, "字幕四角透明")
    check(any(raw[index + 3] > 200 for index in range(0, len(raw), 4)), "字幕有不透明的字")
    check(all(raw[i] <= raw[i + 3] and raw[i + 1] <= raw[i + 3] and raw[i + 2] <= raw[i + 3] for i in range(0, len(raw), 4)), "字幕像素已预乘")
    bits, wide, _height, mem, bitmap = render_osd([("2:00", 80)], "#F5F7F4", 100)
    free_osd_bitmap(mem, bitmap)
    check(40 < narrow < 500 and wide > narrow, f"字宽 {narrow} {wide}")
    temp_cfg.unlink(missing_ok=True)

    cmd = launch_command(True)
    check("pythonw.exe" in cmd.lower() and "--tray" in cmd and "main.pyw" in cmd, cmd)
    packed = format_launch(Path("pythonw.exe"), Path(r"D:\站一下\站一下.exe"), True, True)
    check(packed == '"D:\\站一下\\站一下.exe" --tray', packed)

    if fails:
        print("\n".join(fails))
        return False
    print("self-test ok")
    return True


def main(argv: list[str]) -> None:
    if "--self-test" in argv:
        raise SystemExit(0 if run_self_test() else 1)
    enable_dpi()
    smoke = None
    if "--smoke" in argv:
        index = argv.index("--smoke")
        smoke = Path(argv[index + 1])
    start_tray = "--tray" in argv
    app = App(start_in_tray=start_tray, smoke_path=smoke)
    if "--preview-fast" in argv:
        app.start_preview(prep=3, stand=4, sit=2)
    elif "--preview" in argv:
        app.start_preview()
    app.run()


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except SystemExit:
        raise
    except Exception:
        log_exception("main")
        raise
