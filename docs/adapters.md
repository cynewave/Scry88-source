# Display models

A dashboard is always drawn at 480×1920 pixels, or 1920×480 when turned. An adapter in `scry88/adapters.py` does the rest for its model: finding it, opening it, fitting and encoding the picture, sending it, and saying what the model can do.

| | Lian Li 8.8 | Simulated small display |
|---|---|---|
| Identity | USB 1cbe:a088 | none |
| Pixels | 480×1920 | 320×480 |
| Picture | JPEG, up to 500 KB | RGB565 |
| Pictures a second, at most | 30 | 5 |
| Adjustable light | yes | no |
| Same picture again after | 10 s | 10 s |
| Tested hardware | One panel, by the project owner | A test tool, no hardware |

Try the second one with any schedule:

```bash
scry88 run dashboard.scryprofile --simulate /some/folder
```

It writes `display.png` to that folder. The editor and dashboards need no change for it. A picture with other proportions gets black bars.

A control that a model lacks is switched off and says why.

## Adding a model

A model is only added when all of this is there:

1. A person who owns it and will test releases with it.
2. The USB vendor and product number, checked again on the opened device. Scry88 never opens a device it does not know.
3. A description of the protocol from public documents or the owner's own measurements. No code or keys from the maker's software without permission.
4. The firmware versions that were tested, and the results of these checks on the real display: all four directions, a static and a moving dashboard for 30 minutes, brightness if it has any, unplugging, sleep and wake, and a restart of the service.
5. A rule for `70-scry88.rules` for that one product.
6. Tests with recorded replies, as in `tests/test_replies.py`.

Firmware updates, fans and lighting stay out. README and guide name only models that passed.
