"""Detached OpenPGP signatures with a pinned signer and bounded hashing."""

import argparse
import re
import subprocess
from pathlib import Path

from verify_release import NAME, check_fingerprint, digest, signature


def manifest(folder):
    files = []
    for ext in (".deb", ".rpm", ".pkg.tar.zst", ".whl", "-source.zip"):
        matches = list(folder.glob("*" + ext))
        if len(matches) != 1:
            raise ValueError("Expected exactly one artifact ending in " + ext)
        p = matches[0]
        if (
            p.is_symlink()
            or not p.is_file()
            or not re.fullmatch(NAME, p.name)
        ):
            raise ValueError("Invalid release file")
        files.append(p)
    return files, "".join(f"{digest(p)}  {p.name}\n" for p in files)


def release(folder, fingerprint, sign):
    key = check_fingerprint(fingerprint)
    files, content = manifest(folder)
    sums = folder / "SHA256SUMS"
    if sums.is_symlink():
        raise ValueError("Unsafe manifest")
    gpg = ["gpg", "--no-options", "--batch", "--no-auto-key-retrieve"]
    if sign:
        sums.write_text(content)
        pub = folder / "signer.asc"
        if pub.is_symlink():
            raise ValueError("Unsafe public key destination")
        pub.write_bytes(subprocess.check_output([*gpg, "--armor", "--export", key]))
    for p in [sums, *files]:
        sig = folder / (p.name + ".asc")
        if sig.is_symlink():
            raise ValueError("Unsafe signature destination")
        if sign:
            subprocess.run(
                [
                    *gpg,
                    "--yes",
                    "--local-user",
                    key,
                    "--armor",
                    "--output",
                    sig,
                    "--detach-sign",
                    p,
                ],
                check=True,
            )
        signature(p, sig, folder / "signer.asc", key)
    if sums.read_text() != content:
        raise ValueError("Release manifest mismatch")
    print("Verified all five artifacts and SHA256SUMS against", key)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("fingerprint")
    parser.add_argument("--sign", action="store_true")
    args = parser.parse_args()
    release(args.folder, args.fingerprint, args.sign)
