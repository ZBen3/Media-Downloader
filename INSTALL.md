# Installing Spotify Downloader

- [On a Mac](#on-a-mac) with Apple silicon (M1 or newer). It doesn't work on Intel Macs.
- [On Windows](#on-windows) 10 or 11, 64-bit.

## On a Mac

1. Download `Spotify.Downloader.dmg` from the [latest release](../../releases/latest) and
   double-click it.
2. Drag **Spotify Downloader** into the **Applications** folder shortcut.
3. Eject the DMG (right-click the disk on your Desktop → Eject).
4. Open Launchpad or your Applications folder and find **Spotify Downloader**.

### First launch on a Mac

The app isn't signed through Apple's paid developer program, so macOS blocks
it the first time. You only have to do this once:

1. Double-click **Spotify Downloader** in Applications. macOS says it can't be
   opened. Click **Done**, not "Move to Trash".
2. Open **System Settings → Privacy & Security** and scroll down to the message
   about Spotify Downloader.
3. Click **Open Anyway** and confirm with your password or Touch ID.

On macOS 14 and older you can also right-click the app and choose **Open**.

## On Windows

1. Download `Spotify.Downloader.Windows.exe` from the
   [latest release](../../releases/latest) and open it.
2. Windows may say it protected your PC, because the app isn't signed with a paid
   certificate. Click **More info**, then **Run anyway**.
3. Click through the installer. It doesn't need an administrator.

**Spotify Downloader** is then on your desktop and in the Start menu.

Some Windows 11 PCs have **Smart App Control** turned on, which can block the app
without offering **Run anyway**. The app can't be used there.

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

If the app says it couldn't update itself, do it by hand. Quit the app and
download the new version. On a Mac, drag it into Applications and choose
**Replace**. On Windows, open the new installer. Versions 1.5 and 1.6 for the Mac
always need this.

## Uninstall

On a Mac, drag **Spotify Downloader** from your Applications folder to the Trash.
On Windows, open **Settings → Apps → Installed apps**, find it and choose
**Uninstall**. Your music stays where it is.

Your settings, saved playlists and Spotify login are kept in a hidden folder,
`.spotify_downloader`, in your home folder. To remove them too:

- **Mac:** choose **Go → Go to Folder…** in Finder, enter `~/.spotify_downloader`,
  and move that folder to the Trash.
- **Windows:** enter `%USERPROFILE%` in the address bar of File Explorer, and
  delete the `.spotify_downloader` folder.

## Troubleshooting

**"App can't be opened" on a Mac** → Follow the steps under "First launch on a Mac".

**The app asks for Microsoft Edge WebView2 on Windows** → It shows the app's window,
and most PCs already have it. Install it from the page the app opens, then open the
app again.

**A song fails** → The reason is shown next to it. Click **Choose…** to pick
another source.

**Downloads suddenly stop working** → YouTube may have changed something. Leave
**Keep downloads working** turned on in Settings, and quit and reopen the app
over the next few days. It picks up the fix once there is one.

**YouTube's hourly limit is reached** → Leave the app open. It continues by itself
at the time it shows.

**YouTube is limiting this connection** → Wait a while, turn off
**Acceleration** or lower **Songs at once** in Settings, or add a cookies file there.

**Spotify login doesn't work** → The login uses port 3000 on your computer. If
another program is using it, the app says so. Quit that program and try again.
