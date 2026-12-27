import argparse
import sys
import time
from pathlib import Path

from PIL import Image

from . import media, render, safety, styles, theme, version


def main():
    parser = argparse.ArgumentParser(description="Scry88 console")
    parser.add_argument(
        "command",
        nargs="?",
        default="design",
        choices=[
            "sensors",
            "design",
            "validate",
            "preview",
            "display",
            "run",
            "check-profile",
            "trial",
            "manager",
            "playback",
            "tray",
            "setup",
            "terminal",
            "restore",
            "report",
            "privacy",
            "collect",
            "try-source",
        ],
    )
    parser.add_argument("file", nargs="?")
    parser.add_argument("--wallpaper", help="Trusted local image, animation or video")
    parser.add_argument("--output", help="PNG preview or latest runtime frame")
    parser.add_argument(
        "--usb", action="store_true", help="Enable physical output for run"
    )
    parser.add_argument("--port", help="USB topology path (display or run --usb)")
    parser.add_argument(
        "--frames",
        type=int,
        default=None,
        help="Number of frames, 0 for continuous display",
    )
    parser.add_argument("--display", help="Number of a display set up under Panel, Displays")
    parser.add_argument("--simulate", metavar="FOLDER", help="Run on a simulated small display that writes display.png there")
    parser.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--seconds",
        type=int,
        default=30,
        help="Physical trial deadline (5–300 seconds)",
    )
    parser.add_argument("--fail-fast", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--independent-power",
        action="store_true",
        help="Ignore desktop blanking and suspend signals for USB playback",
    )
    parser.add_argument(
        "--off", action="store_true", help="With setup, stop the background display"
    )
    parser.add_argument("--version", action="version", version="Scry88 " + version())
    args = parser.parse_args()

    if args.frames is None:
        args.frames = 0 if args.command == "run" else 1
    if args.usb and args.command not in ("run", "trial"):
        parser.error("--usb is only for run or trial")
    if args.frames < 0:
        parser.error("frames cannot be negative")
    if args.command == "sensors":
        sensors = render.Sensors()
        time.sleep(0.2)
        values = sensors.sample()
        for key, title in sensors.names.items():
            value = values.get(key, "—")
            print(
                f"{key:36} {str(value) + ('%' if type(value) is int else ''):16} {title}"
            )
        return 0
    if args.command == "setup":
        from . import onboard

        try:
            return onboard.command(args.off)
        except safety.ERRORS as exc:
            print(f"Scry88: {exc}", file=sys.stderr)
            return 1
    if args.command == "report":
        from . import diagnostics

        print(diagnostics.command(), end="")
        return 0
    if args.command in ("collect", "try-source"):
        from . import online

        return online.run() if args.command == "collect" else online.attempt(sys.stdin.read(65536))
    if args.command == "privacy":
        from . import privacy

        if args.file not in (None, "on", "off"):
            parser.error("Use privacy on, privacy off, or privacy alone")
        policy = privacy.change(now=args.file == "on") if args.file else privacy.load()
        print("Private content is " + ("hidden" if policy["now"] else "not hidden by choice"))
        return 0
    if args.command == "restore":
        from . import onboard

        try:
            return safety.command(args.file or onboard.dashboard())
        except (ValueError, OSError) as exc:
            print(f"Scry88: {exc}", file=sys.stderr)
            return 1
    if args.command in ("design", "manager", "tray", "playback", "terminal"):
        from .application import run

        return run(args.command, args.file, args.wallpaper)
    display = None
    if args.command == "run" and (args.usb or args.display) and not args.port and not args.simulate:
        from . import displays

        display = displays.get(args.display or displays.MAIN)
        if args.display:
            if not display or not display["enabled"]:
                print("Scry88: This display is not set up.", file=sys.stderr)
                return 0
            args.file, args.usb = str(displays.source(display)), True
        elif display and Path(args.file or "").resolve() != displays.source(display).resolve():
            # Another schedule, started by hand, only borrows the panel.
            display = None
    if not args.file:
        parser.error("supply a layout path")
    source = players = None
    try:
        if args.command == "trial":
            from .trial import trial

            return trial(args.file, args.port, args.seconds, args.usb)
        if args.command in ("run", "check-profile"):
            from . import runtime

            if args.wallpaper:
                parser.error("Set wallpapers on the individual layouts")
            if args.command == "check-profile":
                plan = runtime.Playlist(args.file)
                print("Valid profile,", len(plan.docs), "layouts")
                return 0
            from .control import Controls

            adapter = None
            if args.simulate:
                from . import adapters

                args.usb, args.independent_power, args.managed = True, True, False
                adapter = adapters.simulated(args.simulate)
            power = None
            if args.usb and not args.fail_fast and not args.independent_power:
                from .power import SystemPower

                power = SystemPower()
            from . import safety, service

            channel = (
                service.connect()
                if args.usb and not args.managed and not args.fail_fast and not args.simulate
                else None
            )
            try:
                return runtime.run(
                    args.file,
                    args.usb,
                    args.port,
                    args.frames,
                    args.output,
                    Controls() if args.managed else channel,
                    power=power,
                    guard=safety.Guard(args.file, "" if not args.display else "@" + args.display) if channel else None,
                    adapter=adapter,
                    display=display,
                    fail_fast=args.fail_fast,
                    trial_seconds=args.seconds if args.fail_fast else None,
                )
            finally:
                if channel:
                    channel.close()
                if power:
                    power.close()
        doc = theme.read(args.file)
        size = theme.validate(doc)
        if args.command == "validate":
            print("Valid layout:", size, len(doc["widgets"]), "widgets")
            return 0
        path, crop = media.load_binding(args.file)
        if args.wallpaper:
            path, crop = args.wallpaper, media.Crop()
        if path and not Path(path).is_file():
            if args.wallpaper:
                raise ValueError("Wallpaper not found")
            print(
                "Saved wallpaper unavailable. Using background color.", file=sys.stderr
            )
            path = None
        from . import clips

        players = clips.Players()
        players.paths = clips.load(args.file, doc)
        players.sync(doc)
        source = media.Background(path) if path else None
        sensors = render.Sensors()
        visible = [w for w in doc["widgets"] if not w.get("hidden")]
        wanted = {w["source"] for w in visible} - set(styles.MEDIA)
        players_wanted = {w.get("player", "") for w in visible if w["source"] == "playing"}
        time.sleep(0.2)
        values = {}
        last = 0
        overlay = None
        history = styles.History()

        def frame():
            nonlocal values, last, overlay
            if source and source.error:
                raise ValueError(source.error)
            if overlay is None or time.monotonic() - last >= 1:
                next_values = sensors.sample(wanted)
                last = time.monotonic()
                if players_wanted:
                    next_values["playing"] = sensors.playing.read(players_wanted)
                next_values["_history"] = history.update(visible, next_values)
                if (
                    overlay is None
                    or next_values["_history"]
                    or any(values.get(k) != next_values.get(k) for k in wanted)
                ):
                    values = next_values
                    values["_papers"] = players.papers
                    overlay = Image.new("RGBA", size)
                    for w in visible:
                        overlay.alpha_composite(
                            render.tile(render.inherit(w, doc), values), (w["x"], w["y"])
                        )
            out = (
                media.behind(source.frame, size, crop, doc)
                if source
                else Image.new("RGB", size, doc["background"])
            )
            if players.active:
                values["_clips"] = players.frames()
                return render.render(doc, values, out)
            out.paste(overlay, mask=overlay)
            return out

        if args.command == "preview":
            frame().save(args.output or "preview.png", "PNG")
            return 0
        from .lianli import Panel, jpeg

        data = jpeg(frame(), doc["rotation"])
        with Panel(args.port) as screen:
            screen.start()
            i = 0
            interval = (
                1 / media.FPS if players.animated or (source and source.animated) else 1
            )
            while True:
                start = time.monotonic()
                screen.frame(data)
                i += 1
                if args.frames == i:
                    break
                time.sleep(max(0, interval - (time.monotonic() - start)))
                data = jpeg(frame(), doc["rotation"])
    except KeyboardInterrupt:
        return 130
    except (*safety.ERRORS, RuntimeError, Image.DecompressionBombError) as e:
        print(f"Scry88: {e}", file=sys.stderr)
        return 1
    finally:
        if players:
            players.close()
        if source:
            source.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
