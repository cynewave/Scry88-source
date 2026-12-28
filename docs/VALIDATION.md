# What has been tested


## 1.0.3

All 697 tests passed in English, German, Turkish and Arabic with PyQt6, again with PySide6, and in a single process with each toolkit. A test that froze in 13 of 180 runs with PySide6 finished in all 150 after the fix. A new test checks the cause directly.

On one computer in Eco, with a portrait video wallpaper, an animated widget and seven others, drawing a picture went from 16.9 to 5.2 ms. The display service with its decoders went from 29.8 to 23.6% of one processor core. Its memory did not go down. Staying on without a monitor was tested with a stand-in panel and monitor, not by switching a real monitor off.

## 1.0.2

All 691 tests passed in English, German, Turkish and Arabic, and again with PySide6. The new tests compare a faded wallpaper on the panel with the designer, for pictures and video, and check that a hidden wallpaper is not decoded. Physical sleep, unplug and overnight tests were not repeated on this version.

## 1.0.1

All 679 tests passed across five isolated groups on the development PC. The new tests check the starter wallpaper binding, both orientations in the gallery and restoring the wallpaper with Undo. Physical sleep, unplug and overnight tests were not repeated on this version.

## Previous versions

Results for version 1.0.0 and the 0.9 builds before it, December 2026. One 480 × 1920 panel (USB ID 1cbe:a088, firmware lianli88_0001_0018) on Ubuntu 26.10 with KDE Wayland.

| Check | Result |
|---|---|
| Eight hours on the real panel, 16 widgets, still wallpaper | Passed on an earlier 0.9 build. No restarts or memory growth |
| Real panel, animated widget, short run | Passed. About 10% of one CPU core and 47 MB of memory on the test PC |
| Install, open, simulate and remove on Ubuntu 24.04 and 26.04, Fedora and Arch | Passed in containers |
| Test suite with PySide6 or PyQt6, Python 3.12 and 3.14 | Passed |
| Upgrade, downgrade and reinstall with a saved dashboard on Ubuntu 26.04, Fedora and Arch | Passed in containers |
| Temporary preview returns the panel after failure, crash, overrun and cancel | Passed with systemd and stand-in services |
| Safe mode starts for a damaged schedule and ends after it is repaired | Passed in simulation under the service's own restrictions |
| Every control has a name for screen readers, and pages work without a mouse | Passed in automatic tests. Not yet tried with a screen reader |
| Alerts trigger once, wait, clear and can be dismissed | Passed in automatic tests and in simulation under the service's own restrictions |
| Widgets and dashboards follow music, a game, a critical alert, a chosen dashboard and a dark screen in order | Passed in automatic tests with a pretend clock. The desktop questions also passed under the service's own restrictions |
| Video widgets play sound at the chosen volume and fall silent when muted or paused | Measured on a private sound server with both players. The owner also heard it through speakers |
| Private content is never sent while locked, unknown, dark, after waking or after reconnecting, in all four orientations | Passed in automatic tests with a pretend panel, lock and clock. The owner also locked and unlocked with a real panel on an earlier 0.9 build, without recorded measurements |
| Moving the picture never cuts off text at the edges | Passed in automatic tests, four orientations |
| Now playing with two players, pause, seek, exit, a hanging player and malformed covers | Passed in automatic tests, and with two pretend players on a private bus |
| Backups survive a full disk, damage, an interrupted restore and a move to another computer | Passed in automatic tests with separate private folders. Not tried between two real computers |
| Sound levels never use a microphone, also when the output is missing or unplugged | Passed in automatic tests, and on a private PipeWire server. Not tried on a PulseAudio server |
| Problem report leaves out planted private words | Passed in automatic tests |
| Systems set to German, Turkish or Arabic | Passed in automatic tests. The app itself is in English only |
| Changed files, wrong signers, and expired or revoked signing keys are refused | Passed with throwaway keys. No release is signed yet |
| World clocks, countdowns and schedules on days when the clocks change | Passed in automatic tests |
| Timers after a pause, a restart and a changed computer clock | Passed in automatic tests |
| Batteries and drive health | Passed with made-up data. Drive health also read on the test PC, which has no battery |
| A design being tried ends by itself, on request, and never turns the screen on | Passed in automatic tests with a pretend clock |
| GNOME Wayland | Passed on an earlier 0.9 build, in a container without a real panel |

## Cost of the performance modes

Simulated panel, 25 seconds each, percent of one core on the test PC. The video program is counted separately.

| Mode | Still page | Moving wallpaper | Video program | Memory |
|---|---|---|---|---|
| Eco | 0.32% | 12.5% | 4.2% | 50 MiB |
| Balanced | 0.64% | 20.1% | 4.1% | 54 MiB |
| Performance | 1.36% | 30.4% | 6.9% | 58 MiB |

On the real panel for a short time each: Performance reached 23.7 of 24 pictures a second with 6 late and 12.3% of a core. Eco reached 7.9 of 8 with 5.3%. A 15-second preview of an unsaved design began after 0.5 seconds and ended by itself at 15.2.

## Data, online sources and several displays

- A producer that stops, sends damaged or too much data, or uses a pipe or link does not hold up drawing. Covered by tests.
- Online sources were tested with stand-in servers: refused keys, no connection, slow, endless and wrong answers, a wrong certificate. Weather was also asked once from the real service, for a sample city. The service ran under its real systemd limits with 20 MiB.
- Keys were tested with a stand-in password store on a private message bus. Home Assistant, OctoPrint, Network UPS Tools, KWallet and GNOME Keyring themselves have not been tried.
- Two simulated panels ran in two programs. One was unplugged, then both came back with their sockets exchanged. Each received only its own dashboards. Two real panels have not been tried.
- A simulated second model with another size and pixel format ran the 16-widget example without changes to it.
- A still page costs 0.60% of a core and 43 MiB, as before these features (0.64%, 42 MiB).

## Not yet tested

- Sleep and wake, and unplugging the panel, with recorded measurements. The owner reports that both worked with the real panel on an earlier 0.9 build
- Moving the panel to another USB socket (covered by simulated tests only)
- An overnight run on the real panel with a moving wallpaper on this exact version
- Other firmware versions, several panels at once, and Intel graphics readings on real hardware
- Processors other than x86-64

## Repeat the checks

Eight hours on a running panel. Find the port with `scry88 manager`.

    python3 tools/overnight.py results --port 1-2

Eight hours of simulated video:

    MALLOC_MMAP_THRESHOLD_=131072 PYTHONPATH=. python3 tools/motion_endurance.py results clip.mp4 --seconds 28800

Sleep and wake. Start this, then put the computer to sleep and wake it:

    python3 tools/resume_check.py 1-2 resume.json
