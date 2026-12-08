import sys


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("-psn")]  # added by old versions of Finder
    from spotify_downloader import downloader
    if args[:1] == [downloader.CHECK]:
        return downloader.check(args[1])
    downloader.use_newest()  # before anything imports yt_dlp
    if args:
        from spotify_downloader.cli import main as cli
        sys.exit(cli(args))
    from spotify_downloader.gui import run
    run()


if __name__ == "__main__":
    main()
