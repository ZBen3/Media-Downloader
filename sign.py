"""Signs a release, so the app can tell that an update comes from its author.

    python sign.py "Spotify Downloader.dmg"    writes "Spotify Downloader.dmg.sig"
    python sign.py --new-key                   makes the key, once

The key stays on the author's Mac. Without it, no new version can be installed by
the app itself. Its public half is PUBLIC_KEY in spotify_downloader/updates.py."""

import os
import sys
from pathlib import Path

from Cryptodome.Hash import SHA512
from Cryptodome.PublicKey import ECC
from Cryptodome.Signature import eddsa

KEY = Path.home() / ".config" / "spotify-downloader" / "signing-key.pem"

if sys.argv[1:] == ["--new-key"]:
    KEY.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = ECC.generate(curve="Ed25519")
    with os.fdopen(os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:  # never replaces a key
        f.write(key.export_key(format="PEM"))
    print("PUBLIC_KEY =", repr(key.public_key().export_key(format="raw").hex()))
else:
    file = Path(sys.argv[1])
    key = ECC.import_key(KEY.read_text())
    signature = eddsa.new(key, "rfc8032").sign(SHA512.new(file.read_bytes()))
    Path(f"{file}.sig").write_text(signature.hex())
