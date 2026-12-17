# Media Downloader

An app for Mac and Windows that takes a Spotify link, finds each song on YouTube Music, YouTube or SoundCloud, and saves it with the right title, artist, album, cover and lyrics. Only download music you have the right to copy.

https://github.com/user-attachments/assets/e5ef4542-4cbe-4792-87fc-a0a400abfc63

![The start screen in winter: snowy mountains above six saved playlists](docs/screenshot.png)

Download it from the [latest release](../../releases/latest), then follow [INSTALL.md](INSTALL.md):

- **Mac** with Apple silicon: `Media.Downloader.dmg`
- **Windows** 10 or 11, 64-bit: `Media.Downloader.Windows.exe`

The app was called Spotify Downloader until version 1.80.1. Files that start with `Spotify.Downloader` in a release are only for updating older versions.

This project isn't connected to Spotify. You only need to log in to Spotify for long or private playlists.

## What you can open

Paste a link, or drag it from your browser and drop it on the window. The button next to the box says **Paste**, **Search** once you type something, and **Clear** when a download has finished. **Clear** only empties the window. Your songs stay.

- Public Spotify playlists, albums and songs, including short `spotify.link` addresses. Without a login, Spotify only shows the first 100 songs of a playlist
- With your own Spotify account logged in under Settings: playlists of any length, your private playlists and Liked Songs (`https://open.spotify.com/collection/tracks`)
- YouTube videos and playlists, saved as music (MP3 unless you pick another format), without the picture
- SoundCloud links. If SoundCloud only offers a 30-second preview, the app looks for the full song elsewhere
- A song name, to search
- A `.csv` from Exportify, TuneMyMusic or Chosic, or your own with `name,artist` columns
- A `.txt` with one YouTube or SoundCloud link per line

## How it behaves

- **Matching:** a result must agree on title, artist and length. Live versions, covers, remixes and sped-up copies are rejected unless that's what you asked for. If nothing is a sure match, the song is marked and you choose.
- **Opening a playlist again** only downloads what's missing. Files from version 1.0 are recognised.
- **Start screen:** your saved playlists are here, each with its cover. Click one to open it. The house button at the top left brings you back.
- **Get new songs** checks every saved playlist and downloads what's missing. A playlist is saved when you download it, unless you leave out more than half of its songs. Each one keeps its own folder and format, and songs you unticked stay out. When the app opens, it tells you which of them have new songs, and downloads nothing until you ask. Albums and song-list files aren't saved.
- **Speed:** YouTube makes every download wait 5 seconds, so the app works on 4 songs at once. Turn on **Acceleration** in Settings for up to 16, depending on your computer. It isn't used with a cookies file, because YouTube can ban accounts that go too fast.
- **YouTube's limit:** without an account, YouTube allows roughly 300 songs an hour. When you reach that, the app waits an hour and continues by itself, as long as you leave it open.
- **Long downloads:** the computer stays awake until they finish, unless you close the lid or run out of battery. If you're in another app, the Dock icon bounces when they're done, or the taskbar button flashes on Windows.
- **Timed lyrics:** with this turned on in Settings, each new song that has them gets an `.lrc` file with the same name. Players that support these show the words as they're sung. Apple Music doesn't.
- **Refresh,** the round arrow left of the box, looks for new songs in your saved playlists and the one you have open, and for a new version of the app. It downloads nothing.
- **Playlist file:** each playlist or album folder gets an `.m3u8` file, so players such as VLC keep the order. It's hidden, like the `.spotify-downloader.json` file that remembers which songs you have. To see it, press **Cmd+Shift+.** in Finder, or on Windows turn off **Hide protected operating system files** in File Explorer's folder options.
- **Apple Music,** only on the Mac: with this turned on in Settings, finished songs are added to the Music app. If everything is already downloaded, the button becomes **Add to Music**.
- **Spotify login:** optional. You log in on Spotify's own page in your browser, so the app never sees your password. It can read your playlists and Liked Songs but not change them, and the login is stored only on your computer. Spotify's page shows the name [Exportify](https://exportify.app), because the app uses that project's registration with Spotify. The two aren't connected.
- **Updates:** when it opens, the app asks GitHub for the newest version number and tells you if yours is older. Click **Update** and it downloads the new version, replaces itself and reopens. It only installs releases signed with the author's key, and never without your click.
- **yt-dlp:** this is the part that does the downloading, and it needs updating whenever YouTube changes. Once a day at most, the app looks on pypi.org for a newer one. It only uses a release that is at least a day old, matches PyPI's checksum and passes a trial start. The new one is used the next time you open the app, and the built-in one stays as a fallback. You can turn this off in Settings under **Keep downloads working**.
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

`./build.sh` installs dependencies into `venv-build`, runs the tests and makes `Media Downloader.dmg`. It needs the newest Python 3.14 from python.org. Each build picks up the newest yt-dlp.

GitHub builds the Windows installer, with the steps in `.github/workflows/windows.yml`. It also runs the tests there, and installs, updates and uninstalls the app. The finished installer is under **Artifacts** on the run's page.

In a release, each app needs its signature next to it: `Media.Downloader.dmg.sig` and `Media.Downloader.Windows.exe.sig`. They are made with the author's key, by `build.sh` for the Mac and with `python sign.py Media.Downloader.Windows.exe` for Windows. A release can have only one of the two apps. The other one then skips it. In your own version, make a key with `python sign.py --new-key` and change `PUBLIC_KEY`, `REPO` and the project number in `RELEASES` in `updates.py`.

## Code

| File in `spotify_downloader/` | Job |
|---|---|
| `load.py` | Works out what was pasted |
| `spotify.py`, `files.py` | Read song lists |
| `account.py` | The optional Spotify login |
| `match.py` | Scores search results |
| `sources.py` | Searches and downloads |
| `audio.py` | Converts and tags |
| `library.py` | Remembers which song is which file |
| `engine.py` | Runs the downloads |
| `updates.py` | Finds and installs newer versions of the app |
| `downloader.py` | Keeps yt-dlp up to date |
| `gui.py`, `ui/index.html` | The window |
| `windows.py` | What works differently on Windows |

© 2026 Azure Innovation by Benjamin Zheng. See [LICENSE](LICENSE). The app also contains other people's software, listed in [THIRD_PARTY.md](THIRD_PARTY.md).
