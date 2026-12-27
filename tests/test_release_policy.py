"""Exercise the actual GitHub release gate in a disposable repository."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/release.yml"
JOBS = yaml.safe_load(WORKFLOW.read_text())["jobs"]


class ReleasePolicy(unittest.TestCase):
    def test_versions_agree(self):
        import re

        root = WORKFLOW.parents[2]
        found = {
            # A tilde makes Debian and Fedora sort a candidate below the final version.
            re.search(pattern, (root / name).read_text(), re.M)[1].replace("~rc", "rc")
            for name, pattern in {
                "pyproject.toml": r'^version = "(.+)"',
                "packaging/control": r"^Version: (.+)-\d+$",
                "packaging/PKGBUILD.in": r"^pkgver=(.+)$",
                "packaging/scry88.spec": r"^Version: (.+)$",
                "CHANGELOG.md": r"^## (\d.+)$",
                "scry88/__init__.py": r'^__version__ = "(.+)"',
            }.items()
        }
        self.assertEqual(len(found), 1, found)
        for name in ("packaging/control", "packaging/scry88.spec"):
            self.assertNotRegex((root / name).read_text(), r"(?m)^Version: [\d.]+rc")

    def test_runs_in_a_public_repository(self):
        for job in JOBS.values():
            self.assertNotIn("private", job["if"])
            self.assertIn("fork", job["if"])

    def test_permissions(self):
        self.assertNotIn("secrets.", WORKFLOW.read_text())
        self.assertEqual(JOBS["draft"]["needs"], ["build", "verify"])
        self.assertIn("github.ref_protected", JOBS["draft"]["if"])
        steps = JOBS["draft"]["steps"]
        self.assertIn("--draft --verify-tag", steps[-1]["run"])
        self.assertIn("--prerelease", steps[-1]["run"])
        # The job that may write and vouch for files never fetches or runs project code.
        self.assertEqual([s["uses"].split("@")[0] for s in steps if "uses" in s], ["actions/download-artifact", "actions/attest"])
        self.assertEqual(set(JOBS["draft"]["permissions"]), {"contents", "id-token", "attestations", "artifact-metadata"})
        for job in JOBS.values():
            for step in job["steps"]:
                if "uses" in step:
                    self.assertRegex(step["uses"], r"@[0-9a-f]{40}$")
        kept = next(s for s in JOBS["build"]["steps"] if "upload-artifact" in s.get("uses", ""))
        self.assertEqual(kept["with"]["name"], steps[0]["with"]["name"])
        # Test tools from the internet never touch the files that are released.
        self.assertFalse([s for s in JOBS["test"]["steps"] if "artifact" in s.get("uses", "")])
        self.assertEqual(JOBS["build"]["needs"], "test")
        for text in (WORKFLOW.read_text(), WORKFLOW.with_name("tests.yml").read_text()):
            for line in text.splitlines():
                if "pip" in line and " install" in line and "apt-get" not in line:
                    self.assertIn("--require-hashes --only-binary :all: -r packaging/locked/", line)
        for file in (WORKFLOW.parents[2] / "packaging/locked").glob("*.txt"):
            for block in file.read_text().replace("\\\n", " ").splitlines():
                if block and not block.lstrip().startswith("#"):
                    self.assertRegex(block, r"^[\w-]+==\S+ .*--hash=sha256:[0-9a-f]{64}")
        for name in ("test", "verify", "build"):
            self.assertNotIn("permissions", JOBS[name])
        for job in JOBS.values():
            for step in job["steps"]:
                if "run" in step:
                    subprocess.run(
                        ["bash", "-n"], input=step["run"], text=True, check=True
                    )

    @unittest.skipUnless(shutil.which("git"), "Needs Git")
    def test_release_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(
                os.environ,
                HOME=tmp,
                GIT_CONFIG_NOSYSTEM="1",
                RUNNER_TEMP=tmp,
                GITHUB_REF_PROTECTED="true",
                RELEASE_ENABLED="true",
                GITHUB_REF_NAME="v1.0.0",
                GITHUB_REF="refs/tags/v1.0.0",
            )

            def run(*cmd, **changes):
                return subprocess.run(
                    cmd,
                    cwd=tmp,
                    env={**env, **changes},
                    text=True,
                    capture_output=True,
                    check=True,
                ).stdout

            run("git", "init", "-b", "main")
            run("git", "config", "user.email", "fixture@example.invalid")
            run("git", "config", "user.name", "Test fixture")
            (Path(tmp) / "pyproject.toml").write_text('[project]\nversion="1.0.0"\n')
            run("git", "add", "pyproject.toml")
            run("git", "commit", "-m", "fixture")
            run("git", "update-ref", "refs/remotes/origin/main", "HEAD")
            run("git", "tag", "v1.0.0")
            gate = JOBS["verify"]["steps"][-1]["run"]
            run("bash", "-c", gate, TMPDIR=tmp)
            for changes in (
                {"GITHUB_REF_PROTECTED": "false"},
                {"RELEASE_ENABLED": ""},
                {"GITHUB_REF_NAME": "v2.0.0"},
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    run("bash", "-c", gate, TMPDIR=tmp, **changes)
            # A tag on a commit that is not the published main branch.
            run("git", "commit", "--allow-empty", "-m", "later")
            run("git", "tag", "-f", "v1.0.0", "HEAD")
            with self.assertRaises(subprocess.CalledProcessError):
                run("bash", "-c", gate, TMPDIR=tmp)
