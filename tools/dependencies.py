"""Write docs/DEPENDENCIES.md from packaging/dependencies.json, or list what is installed.

python3 tools/dependencies.py             write the page
python3 tools/dependencies.py --installed print the versions on this computer"""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "packaging/dependencies.json"
PAGE = ROOT / "docs/DEPENDENCIES.md"
SYSTEMS = {"debian": "Debian, Ubuntu", "fedora": "Fedora", "arch": "Arch"}
NEEDS = {
    "required": ("Always needed", "Also used by the background display."),
    "desktop": ("Needed for the desktop app", "The background display works without these."),
    "optional": ("Optional", "Setup shows how to add these. Everything else works without them."),
}
QUERIES = {
    "debian": ("dpkg-query", "-W", "-f", "${Version}"),
    "fedora": ("rpm", "-q", "--qf", "%{VERSION}-%{RELEASE} "),
    "arch": ("pacman", "-Q"),
}


def load():
    return json.loads(DATA.read_text())


def page(items):
    lines = [
        "# Dependencies and licenses",
        "",
        "<!-- Written by tools/dependencies.py from packaging/dependencies.json. Edit that file. -->",
        "",
        "Scry88 packages contain only Scry88's own files. Your system installs everything below from its own packages, with its own security updates. Licenses are those of the original projects. Your system's packages may include more files under other licenses.",
        "",
    ]
    for need, (title, note) in NEEDS.items():
        lines += [
            f"## {title}", "", note, "",
            "| Software | Used for | Oldest version | License | " + " | ".join(SYSTEMS.values()) + " |",
            "|---" * (4 + len(SYSTEMS)) + "|",
        ]
        for d in items:
            if d["need"] == need:
                names = [", ".join(f"`{n}`" for n in d["packages"].get(s, "").split()) or "Not used" for s in SYSTEMS]
                lines.append(
                    f"| [{d['name']}]({d['source']}) | {d['use']} | {d.get('minimum', 'Any')} | {d['license']} | "
                    + " | ".join(names) + " |"
                )
        lines.append("")
    lines += [
        "NVIDIA readings use `nvidia-smi` if the NVIDIA driver installed it. Scry88 does not install or need it. The background display uses systemd, and Setup uses polkit to ask for your password.",
        "",
        "## Code written with reference to other projects",
        "",
        "The USB code was written with reference to LumaLi and lian-li-linux, both under the MIT license. See [NOTICE](../NOTICE) and the texts in `LICENSES`.",
        "",
        "## Versions on your computer",
        "",
        "From a source checkout, run `python3 tools/dependencies.py --installed`.",
        "",
    ]
    return "\n".join(lines)


def installed(items):
    system = next((s for s, q in QUERIES.items() if shutil.which(q[0])), None)
    if not system:
        raise SystemExit("Needs dpkg-query, rpm or pacman")
    for d in items:
        for name in d["packages"].get(system, "").split():
            done = subprocess.run([*QUERIES[system], name], capture_output=True, text=True)
            version = done.stdout.split()[-1] if not done.returncode and done.stdout.split() else "not installed"
            print(f"{name:32} {version:28} {d['license']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--installed", action="store_true")
    if parser.parse_args().installed:
        installed(load())
    else:
        PAGE.write_text(page(load()))
