# Release guide

## Safe operation

Run `python3 -m scry88 trial examples/day.scryprofile` to validate and encode one frame per page without claiming USB or altering services. Normal playback and the manager retain their existing safeguards. There is no automatic upgrade, driver migration or permanent takeover.

During a hardware test, the trial command accepts `--usb`, an explicit `--port` and a duration of 5–300 seconds with `--seconds`. The user must have read and write access to that port.

After preflight, a transient scry88-trial.service pauses the background display if it is running. The trial stops on any USB error. On exit, startup failure, disconnect or timeout, systemd starts the background display again.

This cannot recover from a failed systemd user manager, lost power or missing USB access. It does not downgrade installed packages. Keep a verified previous package.

## Local validation

Use an isolated Python environment containing PySide6 Essentials, pyte, Pillow, cryptography and PyYAML. Install FFmpeg, libseccomp2 and DejaVu fonts separately. From a checkout run

    python3 -m unittest discover -s tests
    python3 -m scry88 trial examples/day.scryprofile
    PYTHONPATH=. python3 tools/soak.py --seconds 28800 --movie /path/to/test.mp4

The last command is an optional eight-hour simulation. It alternates 16-widget pages, sleeps, wakes and reloads without USB. It checks child shutdown, progress and late resident memory growth. A short run cannot establish overnight reliability. For a smoke test use 120 seconds and a local, looping movie. Check both layout names in `pages_seen` and six sleep transitions and acknowledged reloads. The maximum status gap measures control messages, not video frame intervals. The combined peak sums sampled runtime and direct-child RSS at the same instant. Shared pages can be counted twice. The decoder peak includes all direct children, including transient sensor helpers. File descriptor and child counts are sampled peaks, not cumulative opens.

Build with `python3 packaging/build.py all`, `python3 packaging/build.py wheel` and `git archive --format=zip --prefix=Scry88/ -o dist/Scry88-source.zip HEAD`. Use a clean directory with one artifact per format. Run `bash packaging/install-test.sh PATH` for each native package. Run `bash packaging/upgrade-test.sh OLD NEW` with an earlier and a new package of the same format to check that a saved dashboard survives upgrading, downgrading and reinstalling. This downloads dependencies in ephemeral Docker containers without host directory mounts, device passthrough or a desktop session. Run these scripts on trusted sources only.

## Checking a download

Packages built and attested by the GitHub release workflow (such as [v1.0.3](https://github.com/cynewave/Scry88-source/releases/tag/v1.0.3)) have a record linking each file to its source commit and workflow. No personal signing key is needed. With the [GitHub command line tool](https://cli.github.com), version 2.49 or newer, anyone can verify an attested file:

    gh attestation verify FILE --repo cynewave/Scry88-source

Replace FILE with the downloaded filename. Successful verification confirms the file matches the attestation from this repository's workflow. It cannot help if someone takes over the repository itself, so protect the account with two-step sign-in. Attestations need a public repository.

For any release, download its `SHA256SUMS` into the same folder as the packages to check that the files match their published checksums:

    sha256sum --check --ignore-missing SHA256SUMS

A matching checksum checks download integrity, not build provenance or signature authenticity.

Some historical releases were built locally, including [v1.0.2](https://github.com/cynewave/Scry88-source/releases/tag/v1.0.2). Its packages are unsigned and have no GitHub build attestation. Check their published SHA256SUMS, but do not expect `gh attestation verify` to succeed for them. For new releases, use the protected GitHub release workflow described below. Do not offer locally built packages or manual workflow candidates as releases.

After changing a dependency, edit `packaging/dependencies.json` and run `python3 tools/dependencies.py`. Tests compare the list with all package formats and with what the code imports.

## Before the first public release

1. Create a new, empty public repository and push the prepared single-commit history. Never push an older development history, tags included.
2. In **Settings → Advanced Security**, turn on **Private vulnerability reporting**. SECURITY.md sends people there. Turn on Dependabot alerts and secret scanning too.
3. Protect `main` and add a tag ruleset for `v*` that blocks updates, deletion and force pushes. Then follow the steps below.

## GitHub release workflow

The Scry88 release validation workflow has two paths. Run it manually on main to test, build, exercise video playback and install each native package in a disposable container. Successful builds keep candidates for seven days, where any signed-in GitHub user can download them. No manual run can create a draft. They have no build record, so never distribute them.

For a release, require enforced GitHub rules on v* tags preventing updates, deletion and force pushes. Restrict the release environment to tags matching v* and enable release immutability. Protect main and review workflow changes. Configure independent review where available. Leave RELEASE_ENABLED unset until protections are enforced and verified. This flag is an operational interlock, not a substitute for server-side controls.

After the above checks, set the release environment variable RELEASE_ENABLED to true during a planned release window. Create a tag like v1.0.0rc1 or v1.0.0 on the current main commit, matching the version in pyproject.toml and all native packaging metadata. In `packaging/control` and `packaging/scry88.spec` write a candidate as `1.0.0~rc1`, so that systems see the final version as newer. Drafts of candidates are marked as pre-releases. Do not use a development version for the release path.

A version tag triggers a read-only build and a separate verification job. The gate checks the protected flag, enablement, version and target. Only the final job may write. It checks out no code, writes SHA256SUMS, records where the five files were built, and puts them in a draft. Nothing is public until you review the draft, update its notes and choose **Publish**. Download one file from the draft first and check it as described above. Clear RELEASE_ENABLED after use. Do not reuse a published version.

If the account or workflow is compromised, disable the release gate, withdraw the affected release with a clear notice and issue a new version.

## Desktop and live endurance checks

The designer and Device Manager have separate application launchers. KDE can also expose tray actions. On GNOME without a tray host, run the Device Manager directly. The manager controls its own child only. It checks for a busy interface before starting USB playback. A separately installed user service can reload a saved dashboard with `systemctl --user reload scry88.service`. Avoid enabling resume in both places.

`scry88 setup` installs the per-user service and USB rule. Packages include both.

    python3 tools/overnight.py /path/to/new-results-directory --port 1-2

Replace 1-2 with the selected topology port. Keep the session awake for eight hours. The monitor samples every 30 seconds, writes samples.csv and atomically updates status.json. It checks the PID, systemd restart counter, open USB handle, resident memory, descriptor count and service memory including child processes. A sampling error, instance change or final RSS increase over 24 MiB requires review. Check the journal for shorter disconnects and compare the screen clock against local time. Sampling cannot prove visual correctness or detect every frozen frame. An interrupted report marked running is incomplete.

## Optional: signing with your own key

A personal OpenPGP signature is an extra that also protects people if the GitHub account is taken over, but only if they learned the key's fingerprint somewhere else. It is not part of the release steps. To add it, keep the key on a trusted computer, and never paste private material into a repository, issue or chat.

    gpg --quick-generate-key "Scry88 Releases" ed25519 sign 2y
    python3 tools/sign_release.py dist "$EXPECTED_PRIMARY_FINGERPRINT" --sign

People then check one package with `SHA256SUMS`, `SHA256SUMS.asc` and `signer.asc` in the same folder:

    python3 tools/verify_release.py "$EXPECTED_PRIMARY_FINGERPRINT" scry88_*.deb

It says **Genuine** or **DO NOT INSTALL** with the reason. Back up the key and its revocation certificate offline. A release stops verifying when the key expires, so extend it before then and replace `signer.asc`.
