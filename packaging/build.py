"""Build local packages with native tools. Never install or enable services."""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "packaging"


def revision():
    """The commit being packaged, marked when files differ from it."""
    def git(*args):
        return subprocess.run(
            ["git", "-C", ROOT, *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    # For a build from an exported copy without its git history.
    if os.getenv("SCRY88_REVISION"):
        return os.environ["SCRY88_REVISION"]
    try:
        changed = git("status", "--porcelain", "--untracked-files=no")
        return git("rev-parse", "--short=8", "HEAD") + ("-modified" if changed else "")
    except (OSError, subprocess.CalledProcessError):
        return ""


def stamp(init):
    name = revision()
    if not all(c.isalnum() or c == "-" for c in name):
        raise ValueError("Unexpected revision")
    init.write_text(init.read_text().replace('REVISION = ""', f'REVISION = "{name}"'))


def wheel(out):
    """Build from a stamped copy, so the checkout itself stays unchanged."""
    with tempfile.TemporaryDirectory(prefix="scry88-wheel-") as tmp:
        copy = Path(tmp) / "source"
        copy.mkdir()
        for name in ("scry88", "packaging", "LICENSES"):
            shutil.copytree(
                ROOT / name, copy / name, ignore=shutil.ignore_patterns("__pycache__")
            )
        for name in ("pyproject.toml", "README.md", "LICENSE", "NOTICE"):
            shutil.copyfile(ROOT / name, copy / name)
        stamp(copy / "scry88/__init__.py")
        if os.getenv("SCRY88_LOCKED"):
            # Use the installed tools, whose hashes were checked. Download nothing.
            command = [sys.executable, "-m", "build", "--no-isolation", "--wheel", "--outdir", out, copy]
            subprocess.run(command, check=True)
            return
        tool = ["uv", "build"] if shutil.which("uv") else [sys.executable, "-m", "build"]
        subprocess.run(
            [*tool, "--wheel", "--out-dir" if tool[0] == "uv" else "--outdir", out, copy],
            check=True,
        )


def stage(base):
    def copy(source, target):
        dest = base / "usr" / target
        dest.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        dest.chmod(0o644)

    for pattern in ("*.py", "templates/*", "icons/*"):
        for src in (ROOT / "scry88").glob(pattern):
            copy(src, Path("lib/scry88") / src.relative_to(ROOT))
    (base / "usr/lib/scry88/scry88/launch.py").chmod(0o755)
    stamp(base / "usr/lib/scry88/scry88/__init__.py")
    templates = ROOT / "scry88/templates"
    copy(templates / "70-scry88.rules", "lib/udev/rules.d/70-scry88.rules")
    copy(templates / "scry88.service", "lib/systemd/user/scry88.service")
    unit = base / "usr/lib/systemd/user/scry88.service"
    unit.write_text(unit.read_text().replace("@EXEC@", "/usr/bin/scry88"))
    (base / "usr/bin").mkdir()
    (base / "usr/bin/scry88").symlink_to("../lib/scry88/scry88/launch.py")
    copy(
        PACK / "desktop/scry88.svg",
        "share/icons/hicolor/scalable/apps/scry88.svg",
    )
    for size in (16, 22, 24, 32, 48, 64, 96, 128, 192, 256, 512):
        source = (ROOT / "scry88/icons/scry88.png" if size == 512
                  else PACK / f"desktop/png/{size}/scry88.png")
        copy(source, f"share/icons/hicolor/{size}x{size}/apps/scry88.png")
    copy(ROOT / "scry88/icons/scry88.png", "share/pixmaps/scry88.png")
    copy(PACK / "desktop/scry88.desktop", "share/applications/scry88.desktop")
    for name in (
        "README.md",
        "SECURITY.md",
        "docs/guide.md",
        "docs/INSTALL.md",
        "docs/VALIDATION.md",
        "docs/compatibility.md",
        "docs/RELEASE.md",
        "docs/development.md",
        "docs/ROADMAP.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        *("docs/images/" + f.name for f in sorted((ROOT / "docs/images").glob("*.jpg"))),
        "docs/data-interface.md",
        "docs/DEPENDENCIES.md",
        "docs/images/designer.png",
        "docs/images/setup.png",
        "NOTICE",
        "LICENSE",
    ):
        copy(ROOT / name, "share/scry88/" + name)
    for name in ("LICENSE", "NOTICE"):
        copy(ROOT / name, "share/licenses/scry88/" + name)
    for name in ("examples", "schemas", "LICENSES"):
        for src in (ROOT / name).iterdir():
            if src.is_file():
                copy(src, "share/scry88/" + name + "/" + src.name)


def build(fmt, out):
    with tempfile.TemporaryDirectory(prefix="scry88-build-") as tmp:
        work = Path(tmp)
        base = work / "root"
        stage(base)

        def run(*args, **kw):
            subprocess.run(args, cwd=work, check=True, **kw)

        if fmt == "deb":
            copy_license = base / "usr/share/doc/scry88/copyright"
            copy_license.parent.mkdir(parents=True)
            copy_license.write_text(
                (ROOT / "LICENSE").read_text() + "\n" + (ROOT / "NOTICE").read_text()
            )
            (base / "DEBIAN").mkdir()
            shutil.copyfile(PACK / "control", base / "DEBIAN/control")
            shutil.copyfile(PACK / "refresh-usb.sh", base / "DEBIAN/postinst")
            (base / "DEBIAN/postinst").chmod(0o755)
            run("dpkg-deb", "--root-owner-group", "--build", base, work)
            package = next(work.glob("*.deb"))
            shutil.copyfile(package, out / package.name.replace("~", ""))
            return
        payload = work / "payload.tar"
        run(
            "tar",
            "--sort=name",
            "--owner=0",
            "--group=0",
            "--mtime=@" + os.getenv("SOURCE_DATE_EPOCH", "0"),
            "-cf",
            payload,
            "-C",
            base,
            "usr",
        )
        if fmt == "rpm":
            run(
                "rpmbuild",
                "-bb",
                "--define",
                f"_tmppath {work}",
                "--define",
                f"_dbpath {work}/rpmdb",
                "--define",
                f"_topdir {work}",
                "--define",
                f"_sourcedir {work}",
                "--define",
                "_rpmformat 4",
                "--define",
                "_binary_payload w9.gzdio",
                "--define",
                "__os_install_post %{nil}",
                PACK / "scry88.spec",
            )
            package = next(work.glob("RPMS/noarch/*.rpm"))
        else:
            sha = hashlib.sha256(payload.read_bytes()).hexdigest()
            (work / "PKGBUILD").write_text(
                (PACK / "PKGBUILD.in").read_text().replace("@HASH@", sha)
            )
            (work / "scry88.install").write_text(
                "post_install() {\n"
                + (PACK / "refresh-usb.sh").read_text().replace("#!/bin/sh\n", "")
                + "}\npost_upgrade() { post_install; }\n"
            )
            run(
                "makepkg",
                "--nodeps",
                "--noconfirm",
                env={
                    **os.environ,
                    "PKGEXT": ".pkg.tar.zst",
                    "PKGDEST": tmp,
                    "BUILDDIR": tmp,
                },
            )
            package = next(work.glob("*.pkg.tar.zst"))
        # GitHub changes a tilde in file names, and then the checksums would not match.
        shutil.copyfile(package, out / package.name.replace("~", ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("format", choices=["all", "deb", "rpm", "arch", "wheel"])
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    os.umask(0o022)
    for fmt in ["deb", "rpm", "arch"] if args.format == "all" else [args.format]:
        wheel(out) if fmt == "wheel" else build(fmt, out)
