# Security and privacy

## Report a problem

Please report security problems privately. On this project's GitHub page, open **Security**, then choose **Report a vulnerability**. Do not open a public issue. Include the version, your Linux distribution and steps to reproduce. Leave out personal files and passwords.

This is a volunteer project. Expect a first reply within 14 days. Fixes go into the newest release, which is the only supported version. Scry88 has not had an independent security audit.

## Principles

- Local desktop user only. No network use unless the user adds an online source, no extension execution, automatic installs, telemetry or privileged application process in the new core. Packages install one USB rule. From a checkout, setup installs the same fixed rule through the desktop's administrator prompt, only after you choose Allow access. That rule authorizes the active seat for the entire matching USB device. It cannot limit the USB commands issued by other programs running as the same user.
- Layouts are data. No scripts, custom tags, aliases, arbitrary sensor names, commands, remote URLs, includes, file reads or USB instructions. Inputs are bounded and validated. YAML imports cannot pick wallpaper or output paths. Save to a file you own. Very long numeric inputs, malformed encodings and parser errors should be included in ongoing regression tests.
- Use trusted local media only. Panel wallpaper and widget background paths stay in private per-layout associations outside YAML. Imports and playback use the restricted helper described below. Widget backgrounds accept only still images. The player rejects motion detected in the decoded header and never passes a video to the widget background decoder.
- Hardware output is explicit. Never claim other devices, displace another driver, alter firmware or grant world-write device permissions. The panel's cipher provides protocol compatibility only. Never use it to secure data. Test unplug, busy interfaces, malformed responses and partial writes before calling the new adapter production ready.
- Keep release jobs separate from untrusted pull requests. Pin CI actions by immutable commit, run with read-only repository access, review workflow changes and use protected tags. Do not commit local settings, USB serials, private screenshots, environment files or credentials.
- See [the roadmap](docs/ROADMAP.md) for the hosted catalog, disclosure and release gates.

## Recovery and portable files

Drafts are private local JSON with an absolute media reference, held under a per-editor directory lock. A completed file is synchronized and atomically replaced. It is not encrypted. Protect your account and state directory.

Portable v1 uses an uncompressed ZIP with a bounded directory, a 64 KiB layout, a 1 KiB JSON manifest and at most one 128 MiB wallpaper. Import checks member names, types and sizes and never extracts to archive-supplied paths. Only the framing and version are accepted in the manifest. Application paths are excluded. The original asset itself can contain identifying metadata, hidden areas or audio. Verify ownership before distributing it.

Only accept media from trusted sources. Archive checks cannot authenticate the author. Separate restrictions apply to the media helpers. Validation checks image headers or video stream properties and cannot guarantee every frame is decodable. Share YAML alone when the source of a wallpaper is uncertain.

## Runtime and decoder boundaries

The local profile reads up to 32 pages and 32 scheduled overrides from sibling YAML files. The runtime validates references before playback. The profile cannot opt into physical output. A busy device never triggers a forced detach. Reconnect follows the selected USB topology port, which does not prove a particular unit's serial identity.

The launcher passes a read-only media descriptor on stdin and a pipe for output with a minimal environment. Image helpers load Pillow plugins before applying restrictions and receive no subsequent file-open grants. FFmpeg and FFprobe have restricted read access to the input file, binary, loader, cache and system libraries. They use fixed demuxers. Landlock constrains filesystem access and a seccomp denylist blocks socket creation, networking, signals to other programs, changes to their limits or priority, changes to the mode, owner, dates or attributes of files, and selected process and kernel interfaces. The launcher requires no-new-privileges. Helpers limit address space to 1 GiB, open descriptors to 64 and core and regular-file output to zero. A probe has a six-second timeout and a 16 KiB output limit. The parent checks RGB frame dimensions and lengths and keeps only the most recent frame. Playback refuses to decode if setup fails.

These controls have not received an independent security audit. They do not provide full namespace or CPU isolation. System library reads, filesystem metadata, decoder CPU use and changes to the original file remain concerns. The limits cover individual helper processes and cannot guarantee total RAM consumption. Keep system libraries current and use trusted assets.

## Device manager and startup

Discovery inspects USB metadata only. Exclusive USB claiming remains the final arbiter. Direct CLI hardware commands are separate and require an explicit handover.

The workspace sends a limited set of control messages through its own child's stdin. The systemd USB runtime optionally creates a private named pipe (0600) under the user's private runtime directory (0700), keyed by process ID. The desktop checks the active scry88.service PID, file type, owner and permissions. The pipe accepts brightness 0–100, auto, reload, measure, dismiss and show only. Show names a dashboard by its number in the running schedule, for up to a day. Dismiss hides alert banners. Measure adds one set of counters to the status file and is sent only while the Performance section is open. Reload rereads the configured profile. It cannot supply a path, terminate playback or change a service definition. Other processes running as the same user can send these commands. A separate lock and bounded activation request route desktop launches to the existing window. No network listener, shell interpolation or arbitrary hardware commands are exposed. Its per-user lock also prevents duplicate tray instances. Login startup is optional and stores the selected local profile and port under the user's configuration directory. The desktop launcher contains only the interpreter and application entry point. Unrelated autostart files are left alone. Native packages run one post-install step, which applies the USB rule to a connected panel. They start and enable no services. Beside it the runtime writes a small private status file (0600): state, dashboard file name, brightness, and the last error. It holds no terminal text and no paths to your media, and is removed when the runtime stops. The runtime also keeps the last schedule and layouts that worked, and a count of failed starts, in private files under `scry88/safety` in the state directory. They hold labels and sensor IDs, not media.

Alert rules are fixed comparisons in the schedule file. They cannot run commands or evaluate expressions, and unknown fields are refused. Shared themes contain no alerts. A rule about a closed app reads the names of running programs, never their arguments. The last 50 alert names and times are kept in a private file (0600) in the state directory. The status file lists up to four current alert names.

Conditions for widgets and dashboards use the same fixed comparisons. Media players are asked only whether they are playing, never what. Program names are compared, never window titles or arguments. The desktop is asked only while a dashboard uses such a condition. While a rule decides what is showing, the private status file gives it in words, which can include the name of an app. Shared themes leave out conditions about apps.

Privacy settings are kept per computer in an owner-only file, outside dashboards and schedules, so nothing imported can loosen them. A dashboard can only mark more widgets as private. The display filters a dashboard before it opens any file, sensor or decoder for it, and sends a black picture before it prepares the filtered page. Only a clear "unlocked" from the desktop shows private content. An unknown, late or missing answer, a resume from sleep, and an unreadable settings file all hide it. The lock is checked once a second, so content can stay visible for about two seconds after locking. Pages open in a thread of their own, so a slow drive cannot hold up a lock. Labels and text widgets are shown unless marked. The panel itself may keep its last picture if it loses its connection while powered.

Media players are asked over the session bus, read only. Their text is cut to 200 printable characters. A cover is opened only from a local regular file up to 32 MiB, in the same confined decoder as other pictures, with fixed limits on size and time. Web addresses are never fetched. A player could name any picture file you can read, and it would appear on your panel.

Backups stay on this computer, readable only by their owner. They contain dashboard texts and media locations, but no media, settings or terminal content. Exported `.scrybackup` files never contain locations. An imported file is untrusted: its directory, sizes, names, dashboards and media links are checked first, media is stored only after you agree and only if the confined decoder accepts it, and nothing is used until you restore it.

Sound levels read the monitor of one output chosen on this computer. Sound systems may silently replace a missing source, possibly with a microphone. Scry88 asks them not to, and uses samples only after `parec` names the chosen output's monitor. If it names anything else, at the start or later, listening ends. Samples stay in memory for a fraction of a second.

Sound is decoded by the same confined FFmpeg process as the picture and leaves it only as plain samples of a fixed format. Scry88 passes them to `/usr/bin/pacat` or `/usr/bin/pw-cat`, which connects to the desktop's own sound server. Nothing is recorded, and the microphone is never used. Sound is off by default and is turned off in shared themes.

The problem report is built from fixed words, numbers and lists of known values. Error messages, names, paths, labels and sensor IDs are never copied into it, only matched to a fixed description. It is shown in full first and is saved or copied only by the user. It never leaves the computer by itself.

## Background service

The service runs as the desktop user, never as root. It can open only local (AF_UNIX) sockets, so it has no network access. It cannot gain privileges, create namespaces, make memory both writable and executable, or use system calls outside a service allowlist. Memory is limited to 512 MB. It keeps the user's normal file access, because layouts and media can be in any folder. If memory runs out, Linux ends the video helper first and the panel keeps running.

## Terminal

The terminal is an ordinary shell with the user's own rights, started only when the user opens the terminal window. It belongs to the desktop app. The display service never starts a shell and has no way to send it input.

A terminal widget holds no command, path or setting that could run something, and layouts with unknown fields are refused. Opening, importing or displaying a dashboard starts nothing.

The app writes the visible text to a private file (0600) in the user's runtime directory, which is held in memory. The display service checks the owner, permissions, file type, size, grid and characters before drawing it. Other programs running as the same user can read that file, as they can read much else of that user's. Nothing is written until the user turns on **Show on dashboards**, which is off for every new terminal. The app attempts to remove both the snapshot and its permission record when that is turned off, the window closes (unless the user chose to keep showing it), the screen locks or the terminal ends. The user can allow a shared terminal to stay while the screen is surely locked. That choice is off by default, needs confirmation, is stored on this computer and not in dashboards, and can be taken back at any time. Hiding private content by hand still hides it. Lock detection needs python3-dbus and a desktop that reports it, and is checked once a second. Every service that has answered before must say the screen is unlocked. The login service answers “unlocked” also on desktops that never tell it about a lock, so its word alone counts only after it has reported one. A missing, late or conflicting answer keeps the terminal hidden. Without any such service, the user must confirm before it is shown. The file names its owner by process number and start time, so text left by a crash is not shown. Control characters are removed from pasted text.

## Shared themes

Export removes metadata from the wallpaper copy: EXIF including location, XMP, IPTC, comments, embedded thumbnails, data after the end of a picture, and audio, tags, chapters and notes inside the picture stream (SEI and the like) in video. Kinds of video that cannot be cleaned without loss, such as MPEG-4 Part 2, are refused. Only a rotation tag is kept when a picture needs it. Pixels are not changed, so anything visible in the original picture, including cropped-out areas, is still shared. Files with an unexpected structure are refused.


## Widget files and packs

A widget file is read with the same restricted YAML reader as layouts: no tags, anchors, repeated names or deep nesting, 16 KiB at most, and only known entries with checked values. It has no place for a path, address, command or picture.

A pack is an uncompressed ZIP with a fixed set of entry names. Names, sizes, count, flags, file types and the SHA-256 of each entry are checked before anything is stored, and wallpapers pass the isolated decoder. The hash of each wallpaper is checked again while it is copied. Files are installed together or not at all. Install records can only lead to files in the theme and preset folders. A pack cannot change dashboards, schedules or settings, share a terminal, or turn on a data source. The hashes inside a pack show damage, not who made it. Only the catalog that comes with the app can mark a file as reviewed or withdrawn.

## Data from other programs

Other programs can offer data as JSON files in a private folder (0700) under the runtime directory. A file is opened without following links or waiting, and must be a regular file of the same user that nobody else can write. It may hold 64 KiB, 32 values and 16 jobs. Unknown fields are refused. Data is shown only for programs the user has ticked, and that list stays outside dashboards, themes and packs. Files are read at most once a second and only after a change. Programs running as the same user can write such files, so a tick means trust in the name, not proof of the author. All of this data is hidden in private mode.

## Online sources

The display service may only use local sockets. Online sources run in a second service, `scry88-data.service`, which exists only while at least one source is on. Its memory is limited to 128 MB. A theme, pack or dashboard cannot add a source or cause a request.

- Only the address the user entered is contacted. Redirects, proxies and cookies are not used. Certificates are always verified, and there is no way to turn that off.
- Without encryption, the connected address must belong to this computer or a private network. This is checked before the key is sent.
- An answer may hold 256 KiB and take 20 seconds in all. It is reduced to the format above and checked again. After failures, Scry88 asks less and less often, down to once an hour.
- Keys are stored through the desktop's Secret Service, bound to one source and address. They are not written to settings, logs, reports, backups or the command line. The transfer to the password store uses the local session bus without extra encryption, like other desktop programs. Programs running as the same user may be able to read an unlocked password store.
- Weather sends a location rounded to one decimal, about 10 km, to Open-Meteo. That service also sees the internet address of the network, as every web server does.

## Several displays

Each further display runs in a service instance of its own with the same limits as the first. A display opens only the panel it was assigned: by model and serial number, or by USB socket if the panel has no usable number. A match that is not clear is refused. Serial numbers are stored in a private settings file and are not part of dashboards, packs or backups. Privacy settings and the screen lock apply to every display, and a display can be set to hide private content always.

### Terminal sharing expiry

Each sharing period has a random identifier. The desktop renews a small, owner-only permission file about once a second without rewriting idle terminal text. The reader requires a matching identifier and a live publisher with the original process start time, even for cached frames. On Linux it checks elapsed boot time including suspend and rejects permission from before a detected sleep. The desktop requires a new lock check after wake.

A failed snapshot write or permission renewal stops renewal of the previous text. The editor attempts to revoke both files and retries with a fresh snapshot and new identifier only while sharing remains authorized. If removal fails, the desktop warns and retries every half second while running. Either missing file blocks reading. If both remain or the desktop freezes, permission expires three seconds after the last renewal. The running renderer clears the layer on its next frame. A stalled or disconnected display can retain old pixels. A leftover file may remain readable to processes under the same account. Restart both the desktop and display runtime after upgrading. Older readers do not enforce expiry.
