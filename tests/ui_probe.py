"""Loads the real page in a web view, hidden on the Mac, and prints what it shows, as JSON.
Run by test_ui.py in its own process, because a web view needs the main thread."""

import json
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.resources import files

import webview

MAC = sys.platform == "darwin"
if MAC:
    import AppKit
    import objc
    from PyObjCTools import AppHelper

from spotify_downloader import gui
from spotify_downloader.engine import State
from spotify_downloader.settings import Settings

REASON = "Age-restricted. Add a cookies file in Settings to get it."
STATES = {"new": State(), "have": State("saved", path="/x"), "bad": State("failed", message=REASON),
          "odd": State("review", message="No sure match")}


class FakeApi:
    """Stands in for gui.Api, with a fixed list and no network."""
    covers = False
    changed = []
    opened = []
    skip = []
    updated = got = logins = refreshed = 0
    account = False
    lists = [{"link": "a", "name": "Road Trip", "cover": ""}]
    notice = update_step = ""
    generation = 1
    running = False
    loading = cleared = False
    states = STATES

    def init(self):
        return {"settings": asdict(Settings()), "home": "/Users/x", "version": "9.8", "mac": MAC}

    def update(self, values):
        if "theme" in values:
            gui.show_theme(values["theme"])
        else:
            self.changed.append(values)
        return asdict(Settings()) | values

    def forget(self, link):
        self.lists = []

    def refresh(self):
        self.refreshed += 1

    def open(self, text):
        self.opened.append(text)

    def update_all(self):
        self.updated += 1

    def clear(self):
        self.cleared = True
        self.generation += 1

    def paste(self):
        return "https://open.spotify.com/track/1\n"

    def log_in(self):
        self.logins += 1
        self.account = True

    def get_update(self):
        self.got += 1
        self.update_step = "Downloading version 9.9… 40%"

    def poll(self, generation, rev):
        out = {"generation": self.generation, "loading": self.loading, "error": "", "update": "9.9", "update_step": self.update_step, "account": self.account, "login": False, "login_error": "",
               "running": self.running, "notice": self.notice, "ask_login": bool(self.notice), "folder": "/x", "rev": 1, "changes": {},
               "step": "", "playlists": self.lists}
        if self.cleared:
            del out["changes"], out["rev"], out["folder"]
        elif generation != self.generation:
            out["changes"] = {i: asdict(s) for i, s in self.states.items()}
            out["collection"] = {"name": "Mix", "kind": "playlist", "cover": "", "skipped": 0, "skip": self.skip, "tracks": [
                {"id": i, "title": i, "artist": "A", "album": "", "duration": 1000,
                 "cover": "data:image/gif;base64,R0lGODlhAQABAAAAACw=" if self.covers else ""} for i in self.states]}
        return out


class Outside(BaseHTTPRequestHandler):
    """Some other website."""
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"outside")

    def log_message(self, *args): pass


if MAC:
    class Drag(AppKit.NSObject):
        """A web link being dragged in from another app."""
        def draggingPasteboard(self): return self.board
        def draggingLocation(self): return self.point
        def draggingSource(self): return None
        def draggingSourceOperationMask(self): return AppKit.NSDragOperationEvery
        def draggingSequenceNumber(self): return 1
        def numberOfValidItemsForDrop(self): return 1
        def setNumberOfValidItemsForDrop_(self, n): pass
        def draggingFormation(self): return 0
        def setDraggingFormation_(self, n): pass

        @objc.typedSelector(b"v@:Q@@@@?")
        def enumerateDraggingItemsWithOptions_forView_classes_searchOptions_usingBlock_(self, *args): pass


def drop(window, element, link):
    """Drop a link on the middle of an element. Returns the window's address afterwards."""
    x, y = window.evaluate_js(f"(r => [r.x + r.width / 2, r.y + r.height / 2])(document.querySelector('{element}').getBoundingClientRect())")
    drag = Drag.alloc().init()

    def step(name):
        view = window.native.contentView()
        if name == "draggingEntered_":
            drag.board = AppKit.NSPasteboard.pasteboardWithUniqueName()
            drag.board.clearContents()
            drag.board.writeObjects_([AppKit.NSURL.URLWithString_(link)])
            drag.point = view.convertPoint_toView_(AppKit.NSMakePoint(x, y if view.isFlipped() else view.frame().size.height - y), None)
        getattr(view, name)(drag)

    for name in ("draggingEntered_", "draggingUpdated_", "draggingUpdated_", "prepareForDragOperation_", "performDragOperation_"):
        AppHelper.callAfter(step, name)
        time.sleep(0.2)
    time.sleep(0.5)
    return window.evaluate_js("location.href")


ROW = "rows['{}'].li"
PROBES = {
    "open_is_primary": "document.getElementById('open').classList.contains('primary')",
    "focused": "document.activeElement.id",
    "bad_text": ROW.format("bad") + ".innerText",
    "bad_cut_off": f"[...{ROW.format('bad')}.querySelectorAll('.clip')].some(e => e.textContent.includes('Age') && e.scrollWidth > e.clientWidth)",
    "have_checkbox_visible": "rows.have.check.checkVisibility({visibilityProperty: true})",
    "new_checkbox_visible": "rows.new.check.checkVisibility({visibilityProperty: true})",
    "art_shown": f"{ROW.format('new')}.querySelector('.art, img')?.checkVisibility() ?? false",
    "meta": "document.getElementById('meta').textContent",
    "go": "document.getElementById('go').textContent",
    "progress_role": "document.getElementById('progress').getAttribute('role')",
    "artist_matches_other_rows": "getComputedStyle(rows.bad.li.querySelector('.about')).color === getComputedStyle(rows.new.li.querySelector('.about')).color",
    "version": "document.getElementById('version').textContent",
    "newer": "document.getElementById('newer')?.innerText",
    "overflow": "document.documentElement.scrollWidth > innerWidth",
}


def main():
    api, out = FakeApi(), {}
    html = (files("spotify_downloader") / "ui" / "index.html").read_text("utf-8")
    window = webview.create_window("test", html=html, js_api=api, hidden=MAC, width=620, height=440)

    def wait_for(js):
        for _ in range(100):
            if window.evaluate_js(js):
                return
            time.sleep(0.1)
        raise TimeoutError(js)

    def look():
        try:
            wait_for("typeof rows !== 'undefined' && !!rows.new")
            time.sleep(0.3)
            top, typed = "document.getElementById('open').textContent", "(q => { q.value = '%s'; q.dispatchEvent(new Event('input')) })(document.getElementById('query'))"
            out["top"] = [window.evaluate_js(top)]
            window.evaluate_js(typed % "some song")
            out["top"] += [window.evaluate_js(top)]
            window.evaluate_js(typed % "")
            out["plain"] = {k: window.evaluate_js(js) for k, js in PROBES.items()}
            window.evaluate_js("document.querySelector('[data-filter=problems]').click(); picked.clear(); summary(); document.getElementById('all').click()")
            out["select_all_in_problems"] = window.evaluate_js("[...picked].sort().join()")
            out["file_button"] = window.evaluate_js("document.getElementById('file').checkVisibility()")
            for theme in ("dark", "light"):
                window.evaluate_js(f"document.getElementById('theme').value = '{theme}'; document.getElementById('theme').onchange()")
                time.sleep(0.6)
                out[theme] = {"page": window.evaluate_js("getComputedStyle(document.body).backgroundColor"),
                              "title_bar": str(window.native.effectiveAppearance().name()) if MAC else window.native.is_dark_theme()}
            window.evaluate_js("document.querySelector('.update').click()")
            time.sleep(0.3)
            out["playlists"] = {"shown": window.evaluate_js("document.getElementById('saved').textContent"), "updated": api.updated}
            ask = "document.getElementById('ask')?.checkVisibility()"
            out["ask"] = [window.evaluate_js(ask)]
            api.notice = "Only 100."
            time.sleep(0.6)
            out["ask"] += [window.evaluate_js(ask)]
            window.evaluate_js("document.getElementById('ask')?.click()")
            time.sleep(0.6)
            out["ask"] += [api.logins]
            api.notice, api.account, api.logins = "", False, 0
            time.sleep(0.6)
            start = "document.getElementById('startLogin')?.hidden"
            text = "[...document.querySelectorAll('#empty p span')].filter(e => !e.hidden).map(e => e.textContent).join()"
            out["start_login"] = [window.evaluate_js(start)]
            out["start_text"] = [window.evaluate_js(text)]
            window.evaluate_js("document.getElementById('startLogin')?.click()")
            time.sleep(0.6)
            out["start_login"] += [api.logins, window.evaluate_js(start)]
            out["start_text"] += [window.evaluate_js(text)]
            api.account, api.logins = False, 0
            time.sleep(0.6)
            button = "document.getElementById('login')?.textContent"
            out["login"] = [window.evaluate_js(button)]
            window.evaluate_js("document.getElementById('login')?.click()")
            time.sleep(0.6)
            out["login"] += [api.logins, window.evaluate_js(button)]
            window.evaluate_js("document.querySelector('#newer .primary')?.click()")
            time.sleep(0.6)
            out["newer"] = {"opened": api.got, "text": window.evaluate_js("document.getElementById('newer').innerText.trim()")}
            api.update_step = ""
            time.sleep(0.6)
            window.evaluate_js("document.querySelector('#newer .plain').click()")
            time.sleep(0.6)
            out["newer"]["hidden_by_not_now"] = window.evaluate_js("document.getElementById('newer').hidden")
            refresh = "document.getElementById('refresh')"
            window.evaluate_js(f"{refresh}?.click()")
            time.sleep(0.6)
            out["refresh"] = [api.refreshed, window.evaluate_js("document.getElementById('newer').hidden"), window.evaluate_js(f"{refresh}?.getAttribute('aria-label')"),
                              window.evaluate_js(f"{refresh}?.nextElementSibling.id")]
            window.evaluate_js("document.getElementById('settingsBtn').click()")
            for _ in range(2):
                window.evaluate_js("document.getElementById('accelerate')?.click()")
                time.sleep(0.6)
                out.setdefault("accelerate", []).append([api.changed[-1:], window.evaluate_js("document.getElementById('parallel').disabled")])
            window.evaluate_js("document.getElementById('settings').close()")
            api.changed.clear()
            box, sure = "document.getElementById('update_ytdlp')", "document.getElementById('sure')"
            window.evaluate_js(f"document.getElementById('settingsBtn').click(); {box}.click()")
            time.sleep(0.3)
            out["sure"] = {"asked": window.evaluate_js(f"!!{sure}?.open"), "changed_before_answer": list(api.changed)}
            window.evaluate_js(f"{sure}?.querySelector('[data-close]').click()")
            time.sleep(0.3)
            out["sure"]["kept"] = [window.evaluate_js(f"{box}.checked"), list(api.changed)]
            window.evaluate_js(f"{box}.click(); document.getElementById('turnOff')?.click()")
            time.sleep(0.3)
            out["sure"]["off"] = [window.evaluate_js(f"{box}.checked"), window.evaluate_js(f"!!{sure}?.open"), list(api.changed)]
            window.evaluate_js(f"{box}.click()")
            time.sleep(0.3)
            out["sure"]["on_again"] = [window.evaluate_js(f"!!{sure}?.open"), api.changed[-1:]]
            window.evaluate_js("document.getElementById('settings').close()")
            out["find"] = []
            for text in ("a ODD", "zzz"):
                window.evaluate_js(f"document.querySelector('[data-filter=all]').click(); {{ const f = document.getElementById('find'); if (f) {{ f.value = '{text}'; f.dispatchEvent(new Event('input')) }} }}")
                out["find"].append(window.evaluate_js("[tracks.map(t => t.id).filter(i => !rows[i].li.hidden).join(), document.getElementById('none').hidden ? '' : document.getElementById('none').innerText]"))
            api.covers, api.skip, api.generation = True, ["new"], 2
            wait_for("generation === 2")
            out["find"].append(window.evaluate_js("[tracks.filter(t => !rows[t.id].li.hidden).length, document.getElementById('find')?.value]"))
            out["covers"] = {"art_shown": window.evaluate_js(PROBES["art_shown"]),
                             "picked": window.evaluate_js("[...picked].sort().join()")}
            api.loading = True
            time.sleep(0.6)
            out["loading"] = {"go_disabled": window.evaluate_js("document.getElementById('go').disabled")}
            api.loading, api.running = False, True
            time.sleep(0.6)
            out["refresh"] += [window.evaluate_js(f"{refresh}?.disabled")]
            out["running"] = {"go": window.evaluate_js(PROBES["go"]), "red": window.evaluate_js("document.getElementById('go').className === 'danger'"),
                              "disabled": window.evaluate_js("document.getElementById('go').disabled")}
            # One song half downloaded, one saved and one failed.
            window.evaluate_js("batch = new Set(['new', 'have', 'bad']); state.new = {...state.new, status: 'downloading', progress: .5}; summary()")
            look_at = ("(b => [document.getElementById('count')?.innerText, document.getElementById('count')?.checkVisibility(), b.offsetHeight >= 8, "
                       "b.getAttribute('aria-valuenow'), b.getAttribute('aria-valuetext')])(document.getElementById('progress'))")
            out["progress"] = [window.evaluate_js(look_at)]
            api.running = False
            time.sleep(0.6)
            out["progress"] += [window.evaluate_js(look_at)]
            out["top"] += [window.evaluate_js(top)]  # finished, with a song that failed
            api.loading, api.states, api.generation = False, {"new": State("saved", path="/x")}, 3
            window.evaluate_js("settings.apple_music = true")
            wait_for("generation === 3")
            time.sleep(0.3)
            out["all_saved"] = {"go": window.evaluate_js(PROBES["go"]),
                                "go_disabled": window.evaluate_js("document.getElementById('go').disabled")}
            out["clear"] = [window.evaluate_js(top)]
            window.evaluate_js("document.getElementById('query').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', cancelable: true, bubbles: true}))")
            out["clear"] += [api.cleared]
            window.evaluate_js("document.getElementById('open').click()")
            time.sleep(0.6)
            screen = "[document.getElementById('empty').hidden, document.getElementById('list').hidden, document.activeElement.id]"
            out["clear"] += [api.cleared, window.evaluate_js(screen), window.evaluate_js(top)]
            api.opened.clear()
            window.evaluate_js("document.getElementById('open').click()")
            time.sleep(0.6)
            out["clear"] += [list(api.opened)]
            window.evaluate_js(typed % "")
            api.cleared, api.generation = False, api.generation + 1
            time.sleep(0.6)
            out["clear"] += [window.evaluate_js(screen)]
            window.evaluate_js("document.getElementById('home').click()")
            time.sleep(0.6)
            out["home"] = window.evaluate_js(screen)
            api.opened.clear()
            window.evaluate_js("document.querySelector('.tile').click()")
            time.sleep(0.6)
            out["playlists"]["opened"] = list(api.opened)
            window.evaluate_js("document.querySelector('.remove').click()")
            time.sleep(0.6)
            out["playlists"]["after_remove"] = window.evaluate_js("document.getElementById('shelf').hidden")
            out["music"] = window.evaluate_js("document.getElementById('music').hidden")
            if not MAC:
                real = gui.Api()
                real._window, out["paste"] = window, []
                for text in ("https://open.spotify.com/track/1", ""):
                    subprocess.run(["powershell", "-NoProfile", "-Command", f"Set-Clipboard '{text}'" if text else "Set-Clipboard $null"], check=True)
                    out["paste"].append(real.paste())
                gui.bounce()
                return
            site = HTTPServer(("127.0.0.1", 0), Outside)
            threading.Thread(target=site.serve_forever, daemon=True).start()
            link = f"http://127.0.0.1:{site.server_port}/"
            out["drop"] = {"link": link}
            for where, target, busy in (("box", "#query", False), ("page", "body", False), ("busy_box", "#query", True), ("busy_page", "body", True)):
                api.running = busy
                time.sleep(0.6)
                api.opened.clear()
                out["drop"][where] = [drop(window, target, link), list(api.opened)]
            api.running = False
            time.sleep(0.6)
            api.opened.clear()
            out["drop"]["file"] = [drop(window, "body", "file:///etc/hosts"), list(api.opened)]
        finally:
            window.destroy()

    webview.start(look)
    json.dump(out, sys.stdout)


main()
