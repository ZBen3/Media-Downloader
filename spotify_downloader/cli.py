"""Command line: python -m spotify_downloader LINK [options]"""

import argparse
import sys
from pathlib import Path

from .engine import Engine
from .load import load
from .settings import FORMATS, QUALITIES, SOURCES, Settings


def main(argv: list[str]) -> int:
    saved = Settings.load()
    p = argparse.ArgumentParser(prog="spotify_downloader", description="Run without a link to open the window.")
    p.add_argument("link", help="Spotify playlist, album or song link, a YouTube or SoundCloud link, "
                                "a .csv or .txt file, or a song name")
    p.add_argument("-f", "--format", choices=FORMATS, default=saved.format)
    p.add_argument("-q", "--quality", choices=QUALITIES, default=saved.quality, help="MP3 only")
    p.add_argument("-s", "--source", choices=SOURCES, default=saved.source)
    p.add_argument("-o", "--folder", default=saved.folder)
    p.add_argument("-j", "--parallel", type=int, default=saved.parallel)
    p.add_argument("--accelerate", action="store_true", default=saved.accelerate, help="up to 16 songs at once")
    p.add_argument("--cookies", default=saved.cookies)
    args = vars(p.parse_args(argv))
    link = args.pop("link")
    args["folder"] = str(Path(args["folder"]).expanduser().resolve())
    saved.update(args)

    try:
        collection = load(link, saved.cookies)
    except Exception as e:
        print(e, file=sys.stderr)
        return 1
    if collection.kind == "search":
        collection.tracks = collection.tracks[:1]

    engine = Engine(collection, saved)
    have = sum(s.status == "saved" for s in engine.states.values())
    print(f"{collection.name}: {len(engine.tracks)} songs, {have} already saved")
    if collection.notice:
        print(collection.notice)
    engine.start(list(engine.tracks))
    seen, rev, told = {}, 0, ""
    try:
        while True:
            finished = engine.wait(0.3)
            for id, s in engine.changes(rev).items():
                rev = max(rev, s["rev"])
                if s["status"] in ("done", "failed", "review") and seen.get(id) != s["status"]:
                    seen[id] = s["status"]
                    t = engine.tracks[id]
                    mark = {"done": "saved ", "failed": "FAILED", "review": "UNSURE"}[s["status"]]
                    print(f"{mark}  {t.title} - {t.artist}  {s['message']}".rstrip())
            if finished:
                break
            if engine.notice != told:  # such as a pause
                told = engine.notice
                print(told, end="\n" * bool(told), flush=True)
    except KeyboardInterrupt:
        print("Stopping…")
        engine.cancel()
        engine.wait(15)
        return 130
    if engine.notice:
        print(engine.notice)
    print(f"Files are in {engine.folder}")
    return int(any(s.status in ("failed", "review") for s in engine.states.values()))
