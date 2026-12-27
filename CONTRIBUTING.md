# Contributing

Bug reports, themes and code are welcome. Report security problems privately, as described in [SECURITY.md](SECURITY.md).

## Reporting a bug

Include the Scry88 version, Linux distribution, desktop, and the output of `journalctl --user -u scry88 -n 50`. Check logs and screenshots for personal information first.

## Changing code

1. Read the [development notes](docs/development.md).
2. Keep it small. Scry88 runs all day, so avoid new dependencies, background processes and network access.
3. Add a test, then run `python3 -m unittest discover -s tests`. Tests never need a panel.
4. Say in the pull request whether you tried it on a real panel.

Code is accepted under GPL-3.0-or-later, themes and examples under CC0-1.0, and documentation under CC-BY-4.0. Only submit work you have the right to share.
