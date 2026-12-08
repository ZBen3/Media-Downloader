# Spotify Downloader

A Mac app that takes a Spotify link, finds each song on YouTube Music, YouTube or SoundCloud, and saves it with the right title, artist, album, cover and lyrics. Only download music you have the right to copy.

[Download the latest version](../../releases/latest), then follow [INSTALL.md](INSTALL.md). You need a Mac with Apple silicon.

This project isn't connected to Spotify, and it doesn't need a Spotify login.

## What you can open

- Public Spotify playlists, albums and songs, including short `spotify.link` addresses. Spotify only shows the first 100 songs of a playlist. For longer ones, private ones and Liked Songs, export a `.csv` with [Exportify](https://exportify.app) and open that
- YouTube and SoundCloud links. If SoundCloud only offers a 30-second preview, the app looks for the full song elsewhere
- A song name, to search
- A `.csv` from Exportify, TuneMyMusic or Chosic, or your own with `name,artist` columns
- A `.txt` with one YouTube or SoundCloud link per line

## How it behaves

- **Matching:** a result must agree on title, artist and length. Live versions, covers, remixes and sped-up copies are rejected unless that's what you asked for. If nothing is a sure match, the song is marked and you choose.
- **Opening a playlist again** only downloads what's missing. Files from version 1.0 are recognised.
- **Get new songs** checks every saved playlist and downloads what's missing. A playlist is saved when you download it, unless you leave out more than half of its songs. Each one keeps its own folder and format, and songs you unticked stay out. Albums and song-list files aren't saved.
- **Apple Music:** with this turned on in Settings, finished songs are added to the Music app. If everything is already downloaded, the button becomes **Add to Music**.
- **Updates:** when it opens, the app asks GitHub for the newest version number and tells you if yours is older. It never installs anything itself.
- **Abort** stops everything at once. Finished songs are kept and half-finished ones are removed.

## Formats

| Format | Use it for |
|---|---|
| MP3 | Plays everywhere |
| M4A | Apple devices. Usually saved without re-encoding |
| Opus | Usually the original YouTube audio, untouched. Not for Apple Music |
| FLAC, ALAC | Only if a device demands them. The sources are already compressed, so files get bigger, not better |

## Command line

```bash
venv-build/bin/python -m spotify_downloader "https://open.spotify.com/album/..." --format m4a
```

`--help` lists the options. Without a link, it opens the window.

## Building

`./build.sh` installs dependencies into `venv-build`, runs the tests and makes `Spotify Downloader.dmg`. It needs Python from python.org. If YouTube downloads stop working, rebuild: that picks up the newest yt-dlp.

## Code

| File in `spotify_downloader/` | Job |
|---|---|
| `load.py` | Works out what was pasted |
| `spotify.py`, `files.py` | Read song lists |
| `match.py` | Scores search results |
| `sources.py` | Searches and downloads |
| `audio.py` | Converts and tags |
| `library.py` | Remembers which song is which file |
| `engine.py` | Runs the downloads |
| `updates.py` | Checks for a newer version |
| `gui.py`, `ui/index.html` | The window |

© 2026 Azure Innovation by Benjamin Zheng. See [LICENSE](LICENSE). The app also contains other people's software, listed in [THIRD_PARTY.md](THIRD_PARTY.md).
