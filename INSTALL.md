# Installing Spotify Downloader

You need a Mac with Apple silicon (M1 or newer). It doesn't work on Intel Macs.

## Quick install

1. Download the `.dmg` file from the [latest release](../../releases/latest) and
   double-click it.
2. Drag **Spotify Downloader** into the **Applications** folder shortcut.
3. Eject the DMG (right-click the disk on your Desktop → Eject).
4. Open Launchpad or your Applications folder and find **Spotify Downloader**.

## First launch

The app isn't signed through Apple's paid developer program, so macOS blocks
it the first time. You only have to do this once:

1. Double-click **Spotify Downloader** in Applications. macOS says it can't be
   opened. Click **Done**, not "Move to Trash".
2. Open **System Settings → Privacy & Security** and scroll down to the message
   about Spotify Downloader.
3. Click **Open Anyway** and confirm with your password or Touch ID.

On macOS 14 and older you can also right-click the app and choose **Open**.

## Using it

1. In Spotify, share a playlist, album or song and copy its link.
2. Paste it into the box at the top. The songs appear in a list.
3. Untick anything you don't want, then click **Download**.

Without a login, playlists have to be public and you get the first 100 songs.
For longer or private playlists and your Liked Songs, click **Log in to
Spotify** on the start screen, or **Log in** in Settings, and log in with your
own account in the browser. Spotify's page shows the name Exportify, whose login this app uses.
If the app offered the login because a playlist was cut short, the full one then
loads by itself.

Playlists you download are remembered. When you've added songs to them, click
**Get new songs** on the start screen or under **Playlists**.

If a song says **No sure match**, click **Choose…** to listen to the options
and pick one.

## Updating

The app tells you when there's a new version. Click **Update**. It downloads the
new version, replaces itself and reopens. If songs are still downloading, it
waits for them. Your settings and saved playlists are kept.

Versions 1.5 and 1.6 can't do this yet, so update those by hand: download the
new `.dmg`, quit the app, and drag the new one into Applications, choosing
**Replace**. Do the same if the app says it couldn't update itself.

## Uninstall

Drag **Spotify Downloader** from your Applications folder to the Trash. Your
music stays where it is.

Your settings, saved playlists and Spotify login are kept in a hidden folder,
`.spotify_downloader`, in your home folder. To remove them too, choose
**Go → Go to Folder…** in Finder, enter `~/.spotify_downloader`, and move that
folder to the Trash.

## Troubleshooting

**"App can't be opened"** → Follow the steps under "First launch".

**A song fails** → The reason is shown next to it. Click **Choose…** to pick
another source.

**Downloads suddenly stop working** → YouTube may have changed something. Leave
**Keep downloads working** turned on in Settings, and quit and reopen the app
over the next few days. It picks up the fix once there is one.

**YouTube is limiting this connection** → Wait a while, lower **Songs at once**
in Settings, or add a cookies file there.

**Spotify login doesn't work** → The login uses port 3000 on your Mac. If
another program is using it, the app says so. Quit that program and try again.
