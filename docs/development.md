# Development notes

For people working on Scry88 itself. See also the [roadmap](ROADMAP.md), [validation record](VALIDATION.md), [release process](RELEASE.md) and [security notes](../SECURITY.md).

## Run from your checkout

On the development Ubuntu machine, use the system Python. The current desktop environment already has these dependencies. For a fresh Ubuntu setup:

    sudo apt install ffmpeg libseccomp2 python3-yaml python3-pil python3-cryptography python3-pyside6.qtwidgets python3-pyte fonts-dejavu-core libusb-1.0-0
    python3 -m scry88 design examples/landscape.yaml

Use examples/portrait.yaml for a tall display. Choose a widget from the list or click it, drag it, edit its coordinates and size, change its sensor, label, accent and opacities, then **Save as** a new YAML file. Add text for headings. The last widget in the file is on top. Zero-opacity items remain selectable from the list. The editor normalizes YAML when saving, so keep originals if you need comments or exact formatting.

    python3 -m scry88 validate examples/portrait.yaml
    python3 -m scry88 preview examples/landscape.yaml --output /tmp/preview.png
    python3 -m scry88 design examples/landscape.yaml --wallpaper /path/to/photo.jpg

## Standalone playback without the editor

The headless runtime uses the same YAML layouts as the designer. **Simulation is the default**. These commands leave USB alone and write the latest logical frame to a PNG. Use a new output filename, since subsequent updates replace it.

    python3 -m scry88 check-profile examples/day.scryprofile
    python3 -m scry88 run examples/day.scryprofile --frames 3 --output /tmp/scry88-latest.png

Omit `--frames` for continuous playback. Ctrl+C stops it. A frame limit counts playback ticks, including skipped duplicates. Omit `--output` to avoid writing snapshots. The editor can stay closed. The runtime does not import Qt.

### Media isolation

Wallpapers require Linux Landlock ABI 3 or later and libseccomp2. The helper supports x86-64, AArch64 and RISC-V 64 Linux syscall layouts. Testing has focused on Ubuntu x86-64. The editor, runtime and theme importer send media through restricted helper processes. Unsupported systems can still use color backgrounds. There is no unrestricted decoder fallback. Use trusted local media and see [security notes](../SECURITY.md) for limitations.

## Background service

The background service is generated from [scry88.service](../scry88/templates/scry88.service). Packages install it for `/usr/bin/scry88`. `scry88 setup` writes a per-user copy for a checkout or wheel. It allows no network sockets, limits memory to 512 MB and blocks unneeded system calls. Without `--port` the runtime uses the only connected panel and finds it again after it moves. Use `--port` to choose between several.

To test a profile on the panel for a limited time, run `scry88 trial PROFILE --usb --port PORT --seconds 30`. If the background display is running, it is paused and then restored.

## Build and test

    python3 -m unittest discover -s tests
    python3 -m scry88 validate examples/landscape.yaml
    PYTHONPATH=. python3 tools/memory_check.py
    PYTHONPATH=. python3 tools/memory_check.py /path/to/local.mp4
    python3 packaging/build.py wheel

The wheel provides the scry88 command and Python modules. The source archive includes examples, schemas, tests and build tools. The designer extra selects PySide6. The editor falls back to PyQt6 on the existing desktop. Build dependencies and distro packages are separate. No publisher or signing credentials are required for offline tests.

The YAML editor hint is [layout-v1.json](../schemas/layout-v1.json). The runtime also checks orientation-specific bounds, printable labels and syntax limits. See examples for complete documents. Use the sensors command to list available source IDs. The text source displays a fixed label. Set opacity to 1 and background_opacity to 0 for floating text.

## Project status

Original code uses GPL-3.0-or-later. Examples, templates and schemas use CC0-1.0. Documentation uses CC-BY-4.0. See [LICENSE](../LICENSE) and [NOTICE](../NOTICE). Commercial use is permitted under the applicable terms. Private modifications do not have to be sent upstream. Contributions are welcome. The preserved prototype is excluded from this licensing grant. No affiliation with Lian Li is implied.

### Memory check

Use the following commands for headless playback. The benchmark renders the 16-widget example and encodes JPEG frames without opening USB. It samples resident memory after each tick. Decoder RSS is measured separately. This excludes brief startup peaks and is not a hard memory ceiling.

    PYTHONPATH=. python3 tools/runtime_memory.py
    PYTHONPATH=. SCRY_BENCH_SECONDS=60 python3 tools/runtime_memory.py /path/to/local.mp4

Set SCRY_LAYOUT=examples/styled-16.yaml to profile the mixed gauge, bar and graph layout. Set SCRY_BENCH_SECONDS=60 to run a longer sample. The script opens the 16-widget example in offscreen Qt and samples Linux resident memory every 250 ms. The FFmpeg child is reported separately. RSS includes shared libraries, so summing the processes can double count. Compare runs with the same input, Qt backend and graphics stack. No USB is acquired.

Working limits: 256 KiB per layout file with no widget count, 40 undo steps containing layout data and file references only, 24 cached font sizes, a widget artwork cache budget of roughly 7 MiB and a single latest decoded frame instead of an unbounded queue. Video is decoded to a working frame of at most 1920 pixels on its long side and 2,073,600 pixels total. Codec internals and the original image decode can use more memory. These limits do not impose a hard cap on total process RAM.

## How animated pages stay cheap

`runtime.Page` flattens everything that cannot change between sensor readings into one canvas. Each new video frame then restores and repaints only the clip and any widget that overlaps it. `tests/test_efficiency.py` checks that the result matches the plain renderer. Clips are decoded no larger than they are shown. FFmpeg reads at playback speed, because otherwise it fills its queues with raw frames. `nvidia-smi` runs every three seconds. Loading NVIDIA's library instead would hold about 25 MB of memory permanently.
