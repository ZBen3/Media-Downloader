"""What the app asks of Windows. The Mac versions are where these are used, in gui.py and engine.py."""

import ctypes
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path

APP_ID = "AzureInnovation.SpotifyDownloader"  # the same as in the installer, so the taskbar knows they belong together
WEBVIEW = "https://developer.microsoft.com/microsoft-edge/webview2/consumer/"


@contextmanager
def awake():
    """Keep the PC from going to sleep. Counts for the thread that asks."""
    keep = ctypes.windll.kernel32.SetThreadExecutionState
    keep.argtypes = [ctypes.c_uint]
    keep(0x80000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    try:
        yield
    finally:
        keep(0x80000000)


def reveal(path: Path) -> None:
    if path.is_dir():
        os.startfile(path)
    else:  # as one string: Explorer doesn't understand how Python quotes a list
        subprocess.run(f'explorer /select,"{path}"')


def paste(window) -> str:
    import System.Windows.Forms as forms
    from System import Func, String
    return window.native.Invoke(Func[String](forms.Clipboard.GetText)) or ""  # only allowed from the window's thread


def show_theme(window, theme: str) -> None:
    """Make the title bar and the page light, dark, or ("auto") like the rest of Windows."""
    from Microsoft.Web.WebView2.Core import CoreWebView2PreferredColorScheme as Scheme
    from System import Action
    form = window.native

    def show():
        form.webview.CoreWebView2.Profile.PreferredColorScheme = {"light": Scheme.Light, "dark": Scheme.Dark}.get(theme, Scheme.Auto)
        # pywebview asks this again whenever the colors of Windows change.
        form.is_dark_theme = (lambda: theme == "dark") if theme != "auto" else lambda: type(form).is_dark_theme(form)
        form.update_title_bar_theme()
    form.Invoke(Action(show))


def flash(window) -> None:
    """Flash the taskbar button if another app is in front."""
    user32, handle = ctypes.windll.user32, window.native.Handle.ToInt32()
    if user32.GetForegroundWindow() != handle:
        user32.FlashWindow(handle, True)


def ready() -> bool:
    """Whether to open the window. If the app is already open, shows that one. Says what to do if Windows can't show it."""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    kernel32, user32 = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    kernel32.CreateMutexW(None, False, APP_ID)  # held until the app ends; the installer looks for it too
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        if window := user32.FindWindowW(None, "Spotify Downloader"):
            user32.ShowWindow(window, 9)  # SW_RESTORE
            user32.SetForegroundWindow(window)
        return False
    from webview.platforms.winforms import is_chromium
    if not is_chromium:
        user32.MessageBoxW(None, "Spotify Downloader needs Microsoft Edge WebView2. Install it from the page "
                           "that opens next, then open the app again.", "Spotify Downloader", 0x40)
        os.startfile(WEBVIEW)
    return is_chromium
