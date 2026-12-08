"""Add finished files to a playlist in the Mac's Music app."""

import subprocess
from pathlib import Path

# File names arrive as arguments, so nothing in them can be read as script.
SCRIPT = """
on run argv
    set listName to item 1 of argv
    set added to ""
    set problem to ""
    tell application "Music"
        if not (exists user playlist listName) then make new user playlist with properties {name:listName}
    end tell
    repeat with i from 2 to count of argv
        try
            -- Outside the tell block: Music isn't allowed to look up paths itself.
            set theFile to (POSIX file (item i of argv)) as alias
            tell application "Music"
                set newTrack to (add theFile to library playlist 1)
                duplicate newTrack to user playlist listName
            end tell
            set added to added & i & ","
        on error why number errorCode
            set problem to why
            if errorCode is -1712 then exit repeat -- Music stopped answering, often because a message is open in it
        end try
    end repeat
    return added & linefeed & problem
end run
"""


STUCK = "Music isn't answering. Check it for an open message."


def add(playlist: str, files: list[Path]) -> set[Path]:
    """Returns the files Music accepted."""
    try:
        r = subprocess.run(["osascript", "-", playlist, *map(str, files)], input=SCRIPT,
                           capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(STUCK) from e
    if r.returncode:
        if "-1743" in r.stderr or "Not authorized" in r.stderr:
            raise RuntimeError("Allow Spotify Downloader to control Music in System Settings → "
                               "Privacy & Security → Automation.")
        if "-1712" in r.stderr:
            raise RuntimeError(STUCK)
        raise RuntimeError(r.stderr.strip()[-200:] or "Music didn't respond.")
    added, _, problem = r.stdout.partition("\n")
    if not added:
        if "timed out" in problem:
            raise RuntimeError(STUCK)
        raise RuntimeError(problem.strip() or "Music didn't accept any of them.")
    return {files[int(i) - 2] for i in added.split(",") if i}
