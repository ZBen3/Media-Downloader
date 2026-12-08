"""Loads the real page in a hidden macOS web view and prints what it shows, as JSON.
Run by test_ui.py in its own process, because a web view needs the main thread."""

import json
import sys
import time
from dataclasses import asdict
from importlib.resources import files

import webview

from spotify_downloader import gui
from spotify_downloader.engine import State
from spotify_downloader.settings import Settings

REASON = "Age-restricted. Add a cookies file in Settings to get it."
STATES = {"new": State(), "have": State("saved", path="/x"), "bad": State("failed", message=REASON),
          "odd": State("review", message="No sure match")}


class FakeApi:
    """Stands in for gui.Api, with a fixed list and no network."""
    covers = False
    skip = []
    updated = got = logins = 0
    account = False
    notice = update_step = ""
    generation = 1
    running = False
    loading = False
    states = STATES

    def init(self):
        return {"settings": asdict(Settings()), "home": "/Users/x", "version": "9.8"}

    def update(self, values):
        gui.show_theme(values["theme"])
        return asdict(Settings()) | values

    def update_all(self):
        self.updated += 1

    def log_in(self):
        self.logins += 1
        self.account = True

    def get_update(self):
        self.got += 1
        self.update_step = "Downloading version 9.9… 40%"

    def poll(self, generation, rev):
        out = {"generation": self.generation, "loading": self.loading, "error": "", "update": "9.9", "update_step": self.update_step, "account": self.account, "login": False, "login_error": "",
               "running": self.running, "notice": self.notice, "ask_login": bool(self.notice), "folder": "/x", "rev": 1, "changes": {},
               "step": "", "playlists": [{"link": "a", "name": "Road Trip"}]}
        if generation != self.generation:
            out["changes"] = {i: asdict(s) for i, s in self.states.items()}
            out["collection"] = {"name": "Mix", "kind": "playlist", "cover": "", "skipped": 0, "skip": self.skip, "tracks": [
                {"id": i, "title": i, "artist": "A", "album": "", "duration": 1000,
                 "cover": "data:image/gif;base64,R0lGODlhAQABAAAAACw=" if self.covers else ""} for i in self.states]}
        return out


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
    window = webview.create_window("test", html=html, js_api=api, hidden=True, width=620, height=440)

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
            out["plain"] = {k: window.evaluate_js(js) for k, js in PROBES.items()}
            window.evaluate_js("document.querySelector('[data-filter=problems]').click(); picked.clear(); summary(); document.getElementById('all').click()")
            out["select_all_in_problems"] = window.evaluate_js("[...picked].sort().join()")
            out["file_button"] = window.evaluate_js("document.getElementById('file').checkVisibility()")
            for theme in ("dark", "light"):
                window.evaluate_js(f"document.getElementById('theme').value = '{theme}'; document.getElementById('theme').onchange()")
                time.sleep(0.6)
                out[theme] = {"page": window.evaluate_js("getComputedStyle(document.body).backgroundColor"),
                              "title_bar": str(window.native.effectiveAppearance().name())}
            window.evaluate_js("document.getElementById('listsBtn').click()")
            out["playlists"] = {"shown": window.evaluate_js("document.getElementById('saved').innerText"),
                                "focused_inside": window.evaluate_js("document.getElementById('lists').contains(document.activeElement)")}
            window.evaluate_js("document.querySelector('#lists .update').click()")
            time.sleep(0.3)
            out["playlists"] |= {"updated": api.updated, "closed": not window.evaluate_js("document.getElementById('lists').open")}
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
            out["start_login"] = [window.evaluate_js(start)]
            window.evaluate_js("document.getElementById('startLogin')?.click()")
            time.sleep(0.6)
            out["start_login"] += [api.logins, window.evaluate_js(start)]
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
            api.covers, api.skip, api.generation = True, ["new"], 2
            wait_for("generation === 2")
            out["covers"] = {"art_shown": window.evaluate_js(PROBES["art_shown"]),
                             "picked": window.evaluate_js("[...picked].sort().join()")}
            api.loading = True
            time.sleep(0.6)
            out["loading"] = {"go_disabled": window.evaluate_js("document.getElementById('go').disabled")}
            api.loading, api.running = False, True
            time.sleep(0.6)
            out["running"] = {"go": window.evaluate_js(PROBES["go"]), "red": window.evaluate_js("document.getElementById('go').className === 'danger'"),
                              "disabled": window.evaluate_js("document.getElementById('go').disabled")}
            api.running = False
            api.loading, api.states, api.generation = False, {"new": State("saved", path="/x")}, 3
            window.evaluate_js("settings.apple_music = true")
            wait_for("generation === 3")
            time.sleep(0.3)
            out["all_saved"] = {"go": window.evaluate_js(PROBES["go"]),
                                "go_disabled": window.evaluate_js("document.getElementById('go').disabled")}
        finally:
            window.destroy()

    webview.start(look)
    json.dump(out, sys.stdout)


main()
