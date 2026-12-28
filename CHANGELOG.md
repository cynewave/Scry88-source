# Changelog

## Unreleased

- Keep the panel on when your monitor turns off, under Panel, Screen care. Off at first.
- Moving wallpapers take less processor time to draw, most of all in Eco, where they are also sharper.
- Fixed: the window could freeze for good while it opened another one, seen with PySide6.

## 1.0.2

- Set the opacity of the wallpaper with the slider in the Wallpaper menu.
- The panel can follow the spectrum of the computer's lights. See [the guide](docs/guide.md#follow-the-computers-lights).

## 1.0.1

- Breakwater, Stillwater and Meridian include original portrait and landscape artwork in Setup and Themes.
- Follow widget settings is always available. The preview applies lock visibility and manual privacy choices.
- Customize the private clock with five styles, installed fonts, size, colors and dimming.
- Copy and paste widget selections, save styles and find settings in Panel and Widget options.

## 1.0.0

First public version.

- One desktop app with a dark interface for designing dashboards, scheduling them and controlling the panel
- Drag-and-drop widget gallery, zoom, and free, guided or grid placement
- Video playlists and photo slideshows from chosen files or a folder
- Terminal widget that mirrors a terminal window you type in. Private until you share it, and hidden when your screen locks
- Live status of what the panel confirmed, including when it stops responding
- All-or-nothing saving that also recovers from a crash or power cut
- Warning before saving over a dashboard or schedule file that another program changed
- Ten built-in themes that switch between landscape and portrait, and a one-click look to match each
- Setup window for USB access, a first dashboard, starting at login and optional software
- Safe mode when a dashboard cannot be shown, and a way back to the last one that worked
- Alerts on the panel when a reading is too high or low, a sensor or the network goes missing, or an app stops running
- Widgets that show or hide by themselves, and dashboards that switch while a game, music, an alert or something else you choose is on
- Sound for video widgets, off until you turn it on, with its own volume
- Now playing widget: title, artist, album, cover and progress from your media players
- Sound levels widget: frequency bars or a level meter for a sound output you choose
- Privacy: hide the terminal, pictures and any widget you mark, by hand or while your screen is locked, with a preview
- A choice for when the computer locks: keep displaying, hide private widgets, show only a large clock, or turn the panel off
- Your wallpaper behind the locked clock, if you choose it
- A shared terminal can stay visible while the computer is locked, if you allow it
- Screen care: a brightness limit, dimming while you are away, and small picture movements
- Sound controls for videos in the side panel
- A button to restart the window after an update, and an offer to replace an outdated window when you open Scry88
- Automatic backups of your schedule and dashboards, named versions, side-by-side comparison and restoring only what you choose
- Backup files for moving to another computer, with or without media, and without personal details if you like
- Dashboard check for missing sensors, media that cannot be shown, tiny text, overlaps and a terminal that stays visible
- Performance view, and a problem report without private details that you see before sharing
- Eco, Balanced and Performance modes, and easing off by itself while the computer is busy
- World clocks, countdowns, stopwatches, timers, a Pomodoro timer, reminders and a month calendar
- Processor cores, busy programs, network graph, battery, free space, drive health and measured power
- Widget files and presets, sample data in the preview, colors by value, own minimum, unit and pace for each widget
- Several displays at once, each with its own panel, schedule, direction, brightness and privacy. Tested with simulated panels only
- Display models are separate from dashboards, with a simulated second model
- A written compatibility promise, checked with frozen files
- Jobs and readings from other programs through a documented local data file
- Optional sources: weather, Home Assistant, OctoPrint, UPS and server checks. Off until you add one
- Theme and widget packs with a summary before installing and clean removal
- Landscape and portrait each keep their own arrangement in one dashboard
- Equal-gap guides, exact gaps, linked sizes, copied styles and dashboard colors
- Widget options show only what makes a difference for that kind of widget
- NVIDIA cards are asked only when a widget needs them, and a sleeping laptop card is left asleep
- Optional fade between dashboards, off with reduced motion
- Try an unsaved design on the panel for 15, 30 or 60 seconds
- The next 24 hours of a schedule, with brightness and the reason for each change
- Keyboard control, names for screen readers, and text that follows your desktop's size
- Any number of widgets with system, network, drive and graphics readings, text, pictures and video
- Date and time together in one widget
- Fonts installed on your computer, for a whole dashboard or one widget
- A still picture behind any widget, with its own position and zoom
- A searchable list of readings
- Bars, gauges and graphs with or without their number, and numbers without a bar
- Labels that follow the reading a widget shows until you type your own
- 12-hour or 24-hour time for the whole app or for each clock
- Wallpapers, layers, groups, themes and crash recovery
- Schedules, dimming, sleep, and blanking with the desktop
- Background service with no network access and limited memory
- Theme sharing that removes metadata from wallpaper copies
- Packages for Debian, Ubuntu, Fedora and Arch
