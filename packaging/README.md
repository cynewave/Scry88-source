# Local development packages

For distribution-specific commands, see [Install and use Scry88](../docs/INSTALL.md).

Build from the repository root as an ordinary user. Each target stages a private Python tree under /usr/lib/scry88, a /usr/bin/scry88 launcher, a desktop entry, icon, examples and documentation. Packages also install the USB access rule and the background service. A short post-install step applies the rule to a connected panel. The service stays off until you turn it on in setup. Package installation needs distro dependencies.

| Build command | Output | Build tools |
|---|---|---|
| `python3 packaging/build.py deb` | Debian and Ubuntu .deb | dpkg-deb |
| `python3 packaging/build.py rpm` | Fedora-oriented noarch RPM | rpmbuild, GNU tar |
| `python3 packaging/build.py arch` | Arch .pkg.tar.zst | makepkg, pacman, fakeroot, libarchive, zstd, GNU tar |

Use `all` for all three and `--out DIR` to replace the default dist folder. The builder creates the Arch source payload and checksum for each build. It skips host dependency resolution for cross-building. Install-time dependencies are retained. RPM uses the v4 format. Python 3.10 or newer, system Qt 6 bindings, Pillow, PyYAML, cryptography, DejaVu fonts, libusb and libseccomp are required for the full application. FFmpeg is optional for video. Wallpaper isolation also requires a supported Linux kernel and architecture.

Use the [release guide](../docs/RELEASE.md) for isolated installation checks and detached signature verification. Native packages use PySide6. On Ubuntu 24.04, which does not have it, the .deb uses PyQt6. The application code is GPL-3.0-or-later, docs CC-BY-4.0 and original examples and schemas CC0-1.0. License texts and examples live under /usr/share/scry88 so minimal installations retain them.

For a safe check after installation run `scry88 check-profile /usr/share/scry88/examples/evening.scryprofile`. Run `scry88 manager` for simulated playback. Use writable copies of example files when editing. Before removing the package, run `scry88 setup --off` and turn off tray login. Uninstalling leaves user preferences, layouts and assets in place.

### Desktop branding

Native packages and the wheel install the Scry88 desktop entry, folded 88 SVG, eleven hicolor PNG sizes from 16 through 512 pixels and a pixmaps fallback. The app also carries the ribbon and wordmark in PNG and SVG. Keep the portable desktop key `Icon=scry88`. Render the PNGs from the same SVG when updating the design. A wheel installed in an isolated virtual environment only installs desktop assets inside that environment. Use a native package for automatic desktop menu integration.

Run `python3 packaging/check-branding.py dist/*.deb dist/*.rpm dist/*.pkg.tar.zst dist/*.whl` on locally built artifacts with Pillow, dpkg-deb and bsdtar available. The release workflow runs this check before uploading artifacts.

### Locked build and test tools

The workflows install Python tools only from `packaging/locked`, where every file has a fixed version and SHA-256. The test tools run in their own job, which passes no files to the job that builds the packages. To update them, change to `packaging/locked` and run this for `test` and `build`:

```bash
uv pip compile test.in --generate-hashes --python-version 3.12 --python-platform x86_64-manylinux_2_39 --only-binary :all: --no-header -o test.txt
```

Review the version changes before committing them.
