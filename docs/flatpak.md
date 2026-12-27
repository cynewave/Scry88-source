# Flatpak: possible later, not now

Looked at on December 26, 2026, from the documentation. Nothing was built.

**Result: wait.** The panel itself can now be reached without broad USB access. The background display and the readings cannot be moved into the sandbox without losing protection or features.

| Need | In a Flatpak | Verdict |
|---|---|---|
| The panel | Since Flatpak 1.15.11, `--usb=vnd:1cbe+dev:a088` lets an app ask the USB portal for this one product. The user agrees, and the app gets an open file, which our driver can already use. Needs xdg-desktop-portal 1.19.1 or later and a desktop that supports it. `--device=usb` and `--device=all` would open every USB device, so they are ruled out | Good on recent systems |
| Showing the dashboard before anyone clicks | Every new connection asks the portal. A display that starts at login, and returns after sleep or a loose cable, must not wait for an answer. Whether an earlier answer is remembered depends on the desktop | Open, must be tried |
| The background service | A Flatpak cannot install a systemd user service. The Background portal offers autostart only. Restart after a crash, the memory limit, `AF_UNIX` only, and the system call filter would be lost | Worse than today |
| Decoding pictures and videos | The decoder locks itself in with Landlock and seccomp. Flatpak adds its own filter around that. Whether both work together has to be measured. Without its own lock, decoding must stay off | Open, must be tried |
| Readings | `/sys` and `/proc` are partly visible. Drives are the sandbox's own unless host folders are opened. `nvidia-smi` would need the driver extension. Busy programs would show only our own | Several widgets lose their meaning |
| The terminal | A shell inside the sandbox is of little use. One outside needs `org.freedesktop.Flatpak`, which removes the sandbox | Must be left out |
| Music, screen lock, sleep | Each needs a named D-Bus permission. Music needs access to every player name | Possible |
| Dashboards | The file portal opens single files. A schedule with several dashboards needs a folder | Possible with a chosen folder |

## Try again when

- the USB portal is in the oldest supported release of Ubuntu, Fedora and Arch, and
- a test shows that the panel comes back after login, sleep and unplugging without a question, and
- the decoder's own lock is confirmed inside Flatpak.

A first build would be the editor alone, with the simulator and no panel. That would help people who design themes, and needs no special permission.

Sources: [Flatpak sandbox permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html), [USB portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Usb.html), [USB portal release](https://phoronix.com/news/XDG-Desktop-Porta-1.19.1).
