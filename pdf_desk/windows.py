"""What the app asks of Windows itself.

Whether a file is held open, Explorer, the "Send to" menu, whether apps are set dark, and the window's frame, icon
and place.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import subprocess
import sys
import winreg
from pathlib import Path

from . import APP_NAME

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: a helper process must not flash a console.


# --- Files -----------------------------------------------------------------------------------------------------------

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateFileW.restype = ctypes.wintypes.HANDLE
_kernel32.CreateFileW.argtypes = [ctypes.wintypes.LPCWSTR, ctypes.wintypes.DWORD, ctypes.wintypes.DWORD,
                                  ctypes.wintypes.LPVOID, ctypes.wintypes.DWORD, ctypes.wintypes.DWORD,
                                  ctypes.wintypes.HANDLE]
_kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
INVALID_HANDLE = ctypes.wintypes.HANDLE(-1).value
HELD_OPEN = {32, 33}  # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION


def held_open(path: Path) -> bool:
    """Whether another program holds the file open so that it cannot be written.

    Python reports this as "permission denied", as it does a folder that cannot be written: Windows tells them apart.
    """
    # GENERIC_WRITE, sharing everything, OPEN_EXISTING: the file is neither made nor changed.
    handle = _kernel32.CreateFileW(str(path), 0x40000000, 0x7, None, 3, 0, None)
    if handle != INVALID_HANDLE:
        _kernel32.CloseHandle(handle)
        return False
    return ctypes.get_last_error() in HELD_OPEN


def reveal(path: Path) -> None:
    """Open the file's folder in Explorer with the file selected."""
    subprocess.Popen(["explorer", "/select,", str(path)])


# --- "Send to" -------------------------------------------------------------------------------------------------------

def _sendto_shortcut() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "SendTo" / f"{APP_NAME}.lnk"


def sendto_target() -> str | None:
    """Return what the "Send to" shortcut should start: this exe. None when run from source, which is not put there."""
    return sys.executable if getattr(sys, "frozen", False) else None


def sendto_is_missing() -> bool:
    """Whether the "Send to" menu lacks this app."""
    return not _sendto_shortcut().exists()


def add_to_sendto(target: str) -> None:
    """Put this app in Explorer's "Send to" menu: a shortcut that starts the target, under the target's own icon.

    The shortcut is written by Windows Script Host through PowerShell; the values travel in the environment,
    so no path needs quoting inside the command.
    """
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:DESK_LINK);"
              "$s.TargetPath = $env:DESK_TARGET; $s.Arguments = '';"
              "$s.IconLocation = $env:DESK_TARGET; $s.Save()")
    env = os.environ | {"DESK_LINK": str(_sendto_shortcut()), "DESK_TARGET": target}
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   env=env, check=True, capture_output=True, timeout=30, creationflags=NO_WINDOW)


# --- The window: light or dark, its frame, icon and place ------------------------------------------------------------

_user32 = ctypes.WinDLL("user32")
_user32.LoadImageW.restype = ctypes.wintypes.HANDLE
_user32.LoadImageW.argtypes = [ctypes.wintypes.HINSTANCE, ctypes.wintypes.LPCWSTR, ctypes.wintypes.UINT,
                               ctypes.c_int, ctypes.c_int, ctypes.wintypes.UINT]
_user32.SendMessageW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT,
                                 ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
_user32.GetDC.restype = ctypes.wintypes.HDC  # Without it, a 64-bit handle would be cut to an int.
_user32.GetDC.argtypes = [ctypes.wintypes.HWND]
_user32.ReleaseDC.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HDC]
_gdi32 = ctypes.WinDLL("gdi32")
_gdi32.GetDeviceCaps.argtypes = [ctypes.wintypes.HDC, ctypes.c_int]
_dwmapi = ctypes.WinDLL("dwmapi")
_dwmapi.DwmSetWindowAttribute.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.DWORD, ctypes.c_void_p,
                                          ctypes.wintypes.DWORD]


def system_is_dark() -> bool:
    """Whether Windows is set to show apps in dark mode."""
    try:
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            return winreg.QueryValueEx(handle, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def _colorref(colour: str) -> int:
    """Return the COLORREF (0x00BBGGRR) of a #rrggbb colour."""
    red, green, blue = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return red | green << 8 | blue << 16


def dress_window(hwnd: int, caption: str, text: str, dark: bool) -> None:
    """Colour the title bar and border like the page. Windows 11 takes the colours; Windows 10, only light or dark."""
    handle = ctypes.wintypes.HWND(hwnd)
    # 20: DWMWA_USE_IMMERSIVE_DARK_MODE, 34: BORDER_COLOR, 35: CAPTION_COLOR, 36: TEXT_COLOR
    ground, ink = _colorref(caption), _colorref(text)
    for attribute, value in ((20, int(dark)), (34, ground), (35, ground), (36, ink)):
        _dwmapi.DwmSetWindowAttribute(handle, attribute, ctypes.byref(ctypes.c_int(value)), 4)


def set_window_icon(hwnd: int, icon: Path) -> None:
    """Give the window and its taskbar button the app's icon (run from source, they would show Python's)."""
    handle = ctypes.wintypes.HWND(hwnd)
    # WM_SETICON (0x80) with ICON_BIG (1) at SM_CXICON (11), and ICON_SMALL (0) at SM_CXSMICON (49)
    for which, metric in ((1, 11), (0, 49)):
        size = _user32.GetSystemMetrics(metric)
        image = _user32.LoadImageW(None, str(icon), 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
        if image:
            _user32.SendMessageW(handle, 0x80, which, image)


def work_area() -> tuple[float, float, float, float] | None:
    """Return the screen without the taskbar as (left, top, width, height) in logical pixels (None when unknown)."""
    rect = ctypes.wintypes.RECT()
    if not _user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
        return None
    hdc = _user32.GetDC(None)
    dpi = _gdi32.GetDeviceCaps(hdc, 88) or 96  # LOGPIXELSX
    _user32.ReleaseDC(None, hdc)
    return tuple(edge * 96 / dpi for edge in (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top))
