"""Check that downloaded release files are genuine.

    python3 verify_release.py FINGERPRINT FILE...

Keep SHA256SUMS, SHA256SUMS.asc and signer.asc beside the files. Take the fingerprint
from a place you already trust, never from the same download. This program needs only
Python and gpg, never touches your own keys, and installs nothing."""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NAME = r"[a-zA-Z0-9][a-zA-Z0-9._+~-]*"
# gpg can call a signature good and valid although its key has expired or was revoked.
REFUSED = {
    "BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG", "KEYREVOKED", "KEYEXPIRED",
    "SIGEXPIRED", "NO_PUBKEY",
}


def check_fingerprint(value):
    value = value.replace(" ", "")
    if not re.fullmatch("[A-F0-9]{40}|[A-F0-9]{64}", value):
        raise ValueError("Supply the full uppercase primary key fingerprint")
    return value


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(131072), b""):
            h.update(chunk)
    return h.hexdigest()


def regular(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or linked file: {path.name}")
    return path


def signature(file, sig, public, fingerprint):
    """Accept one good signature by exactly this key, using a keyring of its own."""
    key = check_fingerprint(fingerprint)
    for path in (file, sig, public):
        regular(path)
    with tempfile.TemporaryDirectory(prefix="scry88-verify-") as home:
        gpg = ["gpg", "--homedir", home, "--no-options", "--batch", "--no-autostart",
               "--no-auto-key-retrieve", "--no-auto-check-trustdb"]

        def run(*args):
            return subprocess.run([*gpg, *args], capture_output=True, text=True)

        if run("--import", public.resolve()).returncode:
            raise ValueError("The signer's public key cannot be read")
        result = run("--status-fd=1", "--verify", sig.resolve(), file.resolve())
    status = [
        line.split()[1:] for line in result.stdout.splitlines() if line.startswith("[GNUPG:] ")
    ]
    words = {row[0] for row in status if row}
    valid = [row for row in status if row and row[0] == "VALIDSIG"]
    if words & {"REVKEYSIG", "KEYREVOKED"}:
        raise ValueError(f"The signing key of {file.name} was revoked")
    if words & {"EXPKEYSIG", "KEYEXPIRED", "EXPSIG", "SIGEXPIRED"}:
        raise ValueError(f"The signature or signing key of {file.name} has expired")
    if words & {"BADSIG"}:
        raise ValueError(f"{file.name} was changed after it was signed")
    if result.returncode or words & REFUSED or "GOODSIG" not in words or len(valid) != 1:
        raise ValueError(f"{file.name} has no valid signature by the expected key")
    # The last field is the primary key. A signing subkey has its own fingerprint.
    if key != valid[0][-1]:
        raise ValueError(f"{file.name} was signed by another key")


def listed(text):
    """Names and checksums. Anything unusual makes the whole list invalid."""
    found = {}
    for line in text.splitlines():
        match = re.fullmatch(rf"([0-9a-f]{{64}})  ({NAME})", line)
        if not match or match[2] in found:
            raise ValueError("SHA256SUMS is malformed")
        found[match[2]] = match[1]
    return found


def verify(files, fingerprint):
    for file in files:
        regular(file)
        folder = file.parent
        sums = folder / "SHA256SUMS"
        signature(sums, folder / "SHA256SUMS.asc", folder / "signer.asc", fingerprint)
        wanted = listed(sums.read_text())
        if file.name not in wanted:
            raise ValueError(f"{file.name} is not part of this release")
        if digest(file) != wanted[file.name]:
            raise ValueError(f"{file.name} is damaged or was changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check that Scry88 downloads are genuine")
    parser.add_argument("fingerprint")
    parser.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    if not shutil.which("gpg"):
        sys.exit("Install GnuPG (gpg) first.")
    try:
        verify(args.files, args.fingerprint)
    except (OSError, ValueError) as exc:
        sys.exit(f"DO NOT INSTALL. {exc}")
    print("Genuine:", ", ".join(f.name for f in args.files))
