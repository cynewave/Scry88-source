"""Download checks with disposable keys, and the dependency list against the packages."""

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dependencies  # noqa: E402
import sign_release  # noqa: E402
import verify_release  # noqa: E402

NAMES = ("a.deb", "a.rpm", "a.pkg.tar.zst", "a.whl", "a-source.zip")


@unittest.skipUnless(shutil.which("gpg"), "Needs GPG")
class Signatures(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="s88-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "k"
        self.home.mkdir(mode=0o700)
        old = os.environ.get("GNUPGHOME")
        os.environ["GNUPGHOME"] = str(self.home)
        self.addCleanup(
            lambda: os.environ.pop("GNUPGHOME") if old is None else os.environ.update(GNUPGHOME=old)
        )
        self.addCleanup(subprocess.run, ["gpgconf", "--homedir", self.home, "--kill", "all"])
        self.folder = self.tmp / "d"
        self.folder.mkdir()
        for name in NAMES:
            (self.folder / name).write_text(name)

    def gpg(self, *args):
        return subprocess.run(
            ["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", *args],
            capture_output=True, text=True, check=True,
        ).stdout

    def key(self, name, *when):
        self.gpg(*when, "--quick-generate-key", name, "ed25519", "sign", "10d")
        rows = self.gpg("--with-colons", "--list-keys", name).splitlines()
        return next(r.split(":")[9] for r in rows if r.startswith("fpr"))

    def sign(self, key, *when):
        """Sign as the release tool does, also at an earlier date."""
        (self.folder / "SHA256SUMS").write_text(sign_release.manifest(self.folder)[1])
        self.export(key)
        for name in (*NAMES, "SHA256SUMS"):
            self.gpg(*when, "--yes", "--local-user", key, "--armor", "--detach-sign",
                     str(self.folder / name))

    def export(self, key):
        (self.folder / "signer.asc").write_text(self.gpg("--armor", "--export", key))

    def refused(self, key, words, name="a.deb"):
        with self.assertRaisesRegex(ValueError, words):
            verify_release.verify([self.folder / name], key)

    def test_genuine_and_changed_files(self):
        key = self.key("good")
        sign_release.release(self.folder, key, True)
        files = [self.folder / n for n in NAMES]
        verify_release.verify(files, key)
        spaced = " ".join(key[i:i + 4] for i in range(0, 40, 4))
        verify_release.verify(files, spaced)
        self.assertEqual(
            subprocess.run([sys.executable, "-I", ROOT / "tools/verify_release.py", key, *files],
                           capture_output=True).returncode, 0)

        other = self.key("other")
        self.refused(other, "another key")
        self.refused(key[-16:], "full uppercase")
        (self.folder / "new.deb").write_text("x")
        self.refused(key, "not part of this release", "new.deb")
        (self.folder / "new.deb").unlink()

        (self.folder / "a.deb").write_text("changed")
        self.refused(key, "damaged or was changed")
        done = subprocess.run(
            [sys.executable, "-I", ROOT / "tools/verify_release.py", key, self.folder / "a.deb"],
            capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("DO NOT INSTALL", done.stderr)
        with self.assertRaisesRegex(ValueError, "changed after it was signed"):
            sign_release.release(self.folder, key, False)

        # A new checksum for the changed file breaks the signature of the list.
        (self.folder / "SHA256SUMS").write_text(sign_release.manifest(self.folder)[1])
        self.refused(key, "SHA256SUMS was changed after it was signed")

    def test_expired_key(self):
        then = ("--faked-system-time", "20250101T000000")
        key = self.key("old", *then)
        self.sign(key, *then)
        self.refused(key, "has expired")
        with self.assertRaisesRegex(ValueError, "has expired"):
            sign_release.release(self.folder, key, False)

    def test_revoked_key(self):
        key = self.key("lost")
        self.sign(key)
        verify_release.verify([self.folder / "a.deb"], key)
        note = self.home / "openpgp-revocs.d" / f"{key}.rev"
        note.write_text(note.read_text().replace(":-----BEGIN", "-----BEGIN"))
        self.gpg("--import", str(note))
        self.export(key)
        self.refused(key, "was revoked")

    def test_two_signatures_and_foreign_key(self):
        key, other = self.key("good"), self.key("other")
        self.sign(key)
        sums = self.folder / "SHA256SUMS"
        self.gpg("--yes", "--local-user", key, "--local-user", other, "--armor", "--detach-sign", str(sums))
        (self.folder / "signer.asc").write_text(self.gpg("--armor", "--export", key, other))
        self.refused(key, "no valid signature")
        self.gpg("--yes", "--local-user", other, "--armor", "--detach-sign", str(sums))
        self.refused(key, "another key")
        self.export(key)
        self.refused(key, "no valid signature")

    def test_list_and_links(self):
        good = "a" * 64 + "  a.deb\n"
        self.assertEqual(verify_release.listed(good), {"a.deb": "a" * 64})
        for bad in (good * 2, "a" * 64 + "  ../a.deb\n", "a" * 64 + " *a.deb\n", good + "\n"):
            with self.assertRaises(ValueError):
                verify_release.listed(bad)
        (self.folder / "link.deb").symlink_to("a.deb")
        self.refused("A" * 40, "Missing or linked", "link.deb")


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.items = dependencies.load()

    def named(self, system):
        return {n for d in self.items for n in d["packages"].get(system, "").split()}

    def test_page_is_current(self):
        self.assertEqual(dependencies.PAGE.read_text(), dependencies.page(self.items))

    def test_packages_declare_the_same(self):
        control = (ROOT / "packaging/control").read_text()
        rows = re.findall(r"^(?:Depends|Recommends): (.+)$", control, re.M)
        debian = {re.sub(r" \(.*\)", "", n.strip()) for r in rows for n in re.split(r"[,|]", r)}
        self.assertEqual(debian - {"pkexec", "policykit-1"}, self.named("debian"))

        spec = (ROOT / "packaging/scry88.spec").read_text()
        rows = re.findall(r"^(?:Requires|Recommends): (.+)$", spec, re.M)
        fedora = {re.sub(r" >=.*", "", n.strip()) for r in rows for n in r.split(",")}
        self.assertEqual(fedora, self.named("fedora"))

        build = (ROOT / "packaging/PKGBUILD.in").read_text()
        rows = re.findall(r"^(?:opt)?depends=\((.+)\)$", build, re.M)
        arch = {re.split(r">=|:", n)[0] for r in rows for n in re.findall(r"'(.+?)'", r)}
        self.assertEqual(arch, self.named("arch"))

    def test_python_metadata_agrees(self):
        text = (ROOT / "pyproject.toml").read_text()
        declared = dict(re.findall(r'"([A-Za-z0-9-]+)>=([0-9.]+)"', text))
        self.assertEqual(
            {d["pypi"]: d["minimum"] for d in self.items if "pypi" in d},
            {k: v for k, v in declared.items() if k != "setuptools"},
        )

    def test_every_import_is_listed(self):
        used = set()
        for file in (ROOT / "scry88").glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text())):
                if isinstance(node, ast.Import):
                    used |= {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    used.add(node.module.split(".")[0])
        outside = used - set(sys.stdlib_module_names) - {"scry88"}
        self.assertEqual(outside, {d["import"] for d in self.items if "import" in d})


if __name__ == "__main__":
    unittest.main()
