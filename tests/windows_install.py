"""Installs the real installer on a Windows PC that has nothing to lose, opens the app, updates and uninstalls it.
Run by .github/workflows/windows.yml. Needs dist/ with this version and newer/ with a pretend version 9.0."""

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

APP = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Spotify Downloader"
NAME = "Spotify.Downloader.Windows.exe"
LINK = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Media Downloader.lnk"
DESKTOP = Path(subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                              capture_output=True, text=True, check=True).stdout.strip()) / "Media Downloader.lnk"
OLD = [link.with_name("Spotify Downloader.lnk") for link in (LINK, DESKTOP)]  # the app's name until 1.80.1
user32 = ctypes.windll.user32

# Runs inside the installed app's own Python, with GitHub and the key replaced.
UPDATE = """
import sys
from pathlib import Path
from types import SimpleNamespace
from Cryptodome.Hash import SHA512
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa
from spotify_downloader import updates
key, data = ECC.generate(curve="Ed25519"), Path(sys.argv[1]).read_bytes()
def get(url, **k):
    files = [{"name": updates.FILE + end, "browser_download_url": end or "exe", "size": len(data)} for end in ("", ".sig")]
    return SimpleNamespace(raise_for_status=lambda: None, json=lambda: [{"tag_name": "v9.0", "prerelease": False, "assets": files}],
                           text=eddsa.new(key, "rfc8032").sign(SHA512.new(data)).hex(), iter_content=lambda n: [data])
updates.requests.get, updates.PUBLIC_KEY = get, key.public_key().export_key(format="raw").hex()
assert updates.newer() == "9.0"
with updates.prepared("9.0", lambda share: None) as new:
    old = updates.swap(new)
updates.reopen(old)
"""


def until(check, what, seconds=90):
    end = time.time() + seconds
    while not check():
        if time.time() > end:
            picture("problem")
            sys.exit(f"Failed: {what}")
        time.sleep(0.5)
    print("OK:", what, flush=True)


def window():
    return user32.FindWindowW(None, "Media Downloader")


def picture(name):
    subprocess.run(["powershell", "-NoProfile", "-Command", f"""
        Add-Type -AssemblyName System.Windows.Forms, System.Drawing
        $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
        $i = New-Object System.Drawing.Bitmap $b.Width, $b.Height
        [System.Drawing.Graphics]::FromImage($i).CopyFromScreen(0, 0, 0, 0, $i.Size)
        $i.Save("{Path.cwd() / name}.png")"""], check=True)


def running():
    return "pythonw.exe" in subprocess.run(["tasklist"], capture_output=True, text=True).stdout


def close():
    user32.PostMessageW(window(), 0x10, 0, 0)
    until(lambda: not running(), "closing the window ends the app", 30)


def version():
    text = (APP / "lib/spotify_downloader/__init__.py").read_text() if (APP / "lib/spotify_downloader/__init__.py").exists() else ""
    return text.split('"')[-2] if '"' in text else ""


subprocess.run([Path("dist") / NAME, "/VERYSILENT", "/SUPPRESSMSGBOXES"], check=True, timeout=300)
until(window, "the installed app opens")
assert LINK.exists() and DESKTOP.exists()
print("OK: shortcuts in the Start menu and on the desktop")
time.sleep(8)
picture("window")
first = window()
subprocess.run([APP / "pythonw.exe", APP / "app.py"], timeout=60)  # returns, because the app is already open
assert window() == first
print("OK: it only opens once")
close()

env = os.environ | {"RESOURCEPATH": str(APP)}
shown = subprocess.run([APP / "pythonw.exe", "-m", "spotify_downloader", "--check-downloader", APP / "lib"],
                       env=env, capture_output=True, text=True, check=True, timeout=180).stdout
print("OK: yt-dlp", shown.strip())

for link, old in zip((LINK, DESKTOP), OLD):
    link.rename(old)
subprocess.run([Path("dist") / NAME, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/WAITFOR=0"], check=True, timeout=300)
until(window, "it opens after an update from the old name")
assert LINK.exists() and DESKTOP.exists() and not any(old.exists() for old in OLD)
print("OK: the shortcuts get the new name")
close()

assert version() != "9.0"
DESKTOP.unlink()
subprocess.run([APP / "python.exe", "-c", UPDATE, Path("newer") / NAME], env=env, check=True, timeout=180)
until(lambda: version() == "9.0" and window(), "it updates itself and opens again", 180)
assert LINK.exists() and not DESKTOP.exists()
print("OK: a deleted desktop shortcut stays deleted")
time.sleep(8)
picture("updated")
close()

# Only tells us something if it works: YouTube often refuses computers in data centers.
for source in ("youtube", "soundcloud"):
    r = subprocess.run([APP / "pythonw.exe", "-m", "spotify_downloader", "Monkeys Spinning Monkeys Kevin MacLeod", "-s", source, "-o", source],
                       env=env | {"PYTHONIOENCODING": "utf-8"}, capture_output=True, encoding="utf-8", timeout=300)
    print("A real download from", source, r.returncode, r.stdout, r.stderr[-1500:], [(str(p), p.stat().st_size) for p in Path(source).rglob("*")])

subprocess.run([APP / "unins000.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES"], check=True, timeout=120)
until(lambda: not APP.exists() and not LINK.exists(), "uninstalling removes everything", 60)
