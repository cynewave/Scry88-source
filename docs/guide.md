# Scry88 guide

Every feature in detail. New here? Start with [installation and first use](INSTALL.md).

## One desktop application

Open **Scry88** or run `scry88`. The desktop launcher, tray and commands `scry88 design`, `scry88 playback` and `scry88 manager` all use the same window. Running a command again selects that section in the existing window. Opening another layout prompts before discarding unsaved edits. The simulator and USB worker stay separate so the desktop can close without interrupting the installed service.

- **Design** is where you build a dashboard. Add widgets on the left, arrange them in the middle, and change the selected one on the right. It opens the first dashboard in your schedule, or a built-in one.
- **Send to panel** (Ctrl+Enter) saves the dashboard and shows it on the panel. The message at the bottom reports what the panel confirmed, for example that a schedule is showing something else, the screen is off or the panel is reconnecting. If saving fails, your previous version is kept and nothing is sent. If another program changed the file while you had it open, **Changed elsewhere** appears beside its name. Saving or sending then asks whether to replace the file with your version or load the changed file. Undo reverses loading it. The Schedule page asks the same before it replaces a changed schedule file, but loading one there cannot be undone. If Scry88 or your computer stops in the middle of a save, the previous version is restored the next time Scry88 opens. For a dashboard that is not on the panel yet, choose whether to add it to the rotation or show it alone.
- **Landscape / Portrait**, at the top of Design, matches how your panel is mounted, including upside down. Your widgets are rearranged to fit: blocks side by side in landscape are stacked in portrait. Square 480-pixel blocks keep their exact size. Other layouts may need small adjustments. Undo returns to the previous arrangement, and so does switching straight back. The panel changes when you choose **Send to panel**.
- **Themes** shows pictures of the built-in themes and the ones you saved. The 13 built-in themes are Simple, Minimal, Glass, Daylight, Pastel, Neon, HUD, Racing, Retro, Detailed, Breakwater, Stillwater and Meridian. The last three include separate wallpapers and widget positions for portrait and landscape. Each theme fits both orientations. The pictures, and the theme you choose, follow the dashboard open in Design. Sharing or duplicating a theme keeps the orientation it was saved in.
- **Schedule** sets which dashboards appear, when, and how bright. **Add my open dashboard** adds the one in Design. Select a row and **Edit** to return to it. **Save and use on panel** saves and updates a running panel, and says when it has. A saved theme or a dashboard from another folder is copied beside the schedule. Switching pages keeps unsaved changes. Hiding Design pauses its preview and video.
- **Panel** shows the connection, brightness, units and login choices. **Refresh panel** rereads the saved schedule and dashboards. Saving a file alone does not change the panel. A panel running in the background keeps running when the app closes. **Start** and **Stop** apply only to sessions this window started. Choosing a different schedule switches to the simulator if the background panel is in use, and leaves the panel's schedule untouched.

**Check again** looks for panels (USB ID 1cbe:a088) without claiming them. Starting a USB session from the app requires choosing the panel and confirming. A panel that another program is using is never taken over.

**Setup…** opens the first-time setup again. It finds the panel, asks for USB access if needed, and can start the background display. It says when no panel is connected or another program is using it. If videos, the terminal, or sleep and lock detection need more software, it lists them with a command to copy for Debian, Ubuntu, Fedora or Arch. Everything else works without them. It keeps an existing dashboard. **Show my dashboard on the panel, even when this window is closed** turns the background display on or off. **Clock and temperature** applies to every theme. Theme limits and alerts stay in Celsius.

With a tray host, closing the window hides it when tray login is enabled or an app-owned session is running. Otherwise closing exits the app. **Quit** asks about unsaved changes and stops app-owned playback. Tray startup loads the controller first and defers the editor until Design opens.

**Open Scry88 in the system tray** manages the current user's XDG autostart entry. **Also start the schedule from the tray** remembers the chosen schedule and panel after confirmation. To change that choice, turn the second option off and on again. With one panel connected, startup follows it to any USB socket. With several, it uses the confirmed one. Installation enables neither option.

### Brightness and sleep

In **Schedule → Brightness**, choose the usual brightness from 1 to 100%, then add dim or screen-off times. Use weekday abbreviations and local times. Up to 32 nonoverlapping periods may cross midnight. These are independent of theme schedules. See [evening.scryprofile](../examples/evening.scryprofile) for dimming at 20:00, sleep at 23:00 and normal brightness at 07:00. Older profiles leave hardware brightness unchanged until an override is used.

Turning the screen off sends a black frame at 1% brightness, suspends sensor discovery and sampling, and closes the wallpaper decoder. A periodic black frame checks the connection. The panel remains powered. **Turn screen on** applies the selected percentage until **Follow schedule** or stop. For profiles without a configured normal level, returning to automatic control after an override uses 70% because the hardware's prior brightness cannot be read back. Stopping playback does not restore the previous controller's settings.

See [native package instructions](../packaging/README.md) for Debian, RPM and Arch builds.

### Follow desktop power

Normal `scry88 run PROFILE --usb` playback follows Linux monitor power and system sleep automatically. It watches the DRM connectors once per second. After seeing an active monitor, it blanks the panel when all real monitors switch off. A computer started without a monitor can still use the panel. This follows monitor power, not a separate idle timeout or screen lock. To keep the panel on, use **Panel → Screen care → Keep the panel on when my monitor turns off**.

On systems with logind, dbus-python and PyGObject, the runtime requests a short delay to send a black frame at 1% brightness and release the USB interface before sleep. This is the panel's simulated sleep mode. It does not cut USB power. Wake reopens the display on its existing port and reevaluates the active profile and brightness schedule. A scheduled sleep remains in effect. If there is no configured brightness, the normal fallback after blanking is 70%. Set an explicit profile brightness to choose another value.

Without the optional D-Bus bindings, the runtime can still follow DRM and detect elapsed suspend time after waking, but cannot guarantee blanking before suspend. Use `--independent-power` to leave the USB runtime under its own schedule. These options do not change desktop power settings or initiate sleep. The simulator, short hardware trial and one-shot display command remain independent.

### Build a schedule

A schedule is a `.scryprofile` file. In **Schedule**, choose **Open** to try [day.scryprofile](../examples/day.scryprofile). Save schedules beside the dashboards they use. Keep each set in one folder and use regular files without symlinks. To combine a saved library theme and a layout from another folder, first open the layout and save a copy to Themes.

1. **Dashboards** loops through up to 32 dashboards. Use **Add dashboard file** for a YAML file or **Add saved theme** for a local library copy. Set each duration from 1 to 86,400 seconds and move rows into order.
2. **Set times** temporarily replaces the loop with a dashboard for specified weekdays and times. Choose up to 32 windows. Pick the days with the weekday buttons. **Undo remove** at the top brings back rows you removed by mistake. Quote times like `"22:00"` in hand-written YAML. An overnight window belongs to its starting day. Start is inclusive and end exclusive. Overlaps are rejected. When a window ends, playback restarts at page one. Schedules follow local wall time, including clock changes. Page durations use a monotonic clock.
3. **Sensor swaps** lists sensors the dashboards ask for, with missing ones first. Choose a replacement from this computer, then choose **Check**. For example, `remap: {cpu3: cpu1}` redirects all references to CPU core 3 to core 1 in this profile. Mappings are applied once and leave the original YAML unchanged. Match units and thresholds manually. Missing readings show a dash. Discovery refreshes approximately once a minute.
4. **Check** checks layouts, schedules and mappings and reports missing sensors. **Save as** writes a local YAML file with the `.scryprofile` extension. Start the standalone runtime with the saved filename. Send SIGHUP to that runtime to reload a saved profile. Invalid layout or schedule changes leave the prior profile in memory. A failed wallpaper uses the page color.

Profiles contain no USB permission or decoder commands. Only the active page owns a decoder and graph history. Animation runs at up to 12 fps. Static pages skip unchanged renders and retain at most one compressed keepalive frame for physical output. A disconnected display releases its decoder. Reconnect delays double from 1 second to a maximum of 30 seconds. **Refresh panel** interrupts the current wait in a managed session. Once the panel has been opened, the runtime retries its USB socket even if Linux changes the device address. With automatic selection and a usable serial, it also checks for a single matching panel on another socket after three misses. A different or missing serial is rejected if the original was known. Without a serial, reconnect on the same socket or stop playback and explicitly select the new socket. An explicit port stays pinned. Identical or absent serials cannot distinguish physical units, so use explicit ports for multiple displays and verify placement before sharing sensitive content. Physical output is opt-in via `run --usb` and must wait until any other driver has released the panel. Reconnection has been tested with a simulated adapter only.



**Fade between dashboards** on the **Dashboards** tab blends for a quarter of a second. It stays off while **Reduce motion** is on under **Performance**, or while animations are off in your desktop's settings.

### Look at the day ahead

**Next 24 hours…** on the **Schedule** page shows which dashboard and brightness apply, and why. Move the slider or choose another start to look at any time, also with changes you have not saved. Rules that depend on what happens, such as a game, are listed below it.

### Try a design on the panel

**Try**, beside **Send to panel**, shows the open design for 15 seconds, 30 seconds or a minute, without saving it. The same choices are in the **File** menu. The panel then goes back to what applies at that moment, even if you close the window. **Back to automatic** on the **Panel** page ends it early. A dark screen stays dark.

## Finding settings and reusing widgets

Use **Find setting…** or Ctrl+F in Panel or Widget options. Type a few words and press Enter to jump to the match. In Widget options the search covers settings available for the current widget.

In **Arrange**, choose **Copy widgets** (Ctrl+C) and **Paste widgets** (Ctrl+V) with the canvas focused. The selection stays inside the designer until another copy or closing the window. Widgets with local media bindings must be pasted in their original dashboard. Paste, duplicate, alignment and distribution can be undone with Ctrl+Z.

Choose **Arrange → Save widget style…** to save the appearance of the first selected layer. **Apply widget style…** applies it to all selected widgets without copying readings, content, background files or privacy choices. **Delete widget style…** removes a named style. Styles stay on this computer.

## Layers and groups

Ctrl-click widgets on the canvas or in **Layers** to add or remove them from the selection. Shift-click selects a range in the list. Drag a selected widget to move the set together, or focus the canvas and use arrows for 1 px and Shift+arrows for 10 px. The entire selection stops at the display edge. Drag an amber corner handle to resize multiple selected widgets together. Hold Shift to preserve proportions. The opposite corner stays fixed and each widget remains at least 64 × 64 pixels.

- **Group** (Ctrl+G) makes a persistent group. Selecting any member selects the whole group. Grouping multiple groups combines them into one. **Ungroup** (Ctrl+Shift+G) lets you edit individual members again.
- **Raise** and **Lower** shift selected layers one step without reversing their order. A locked neighbor blocks that step. **Duplicate** (Ctrl+D) assigns new group IDs.
- **Lock** prevents moving, resizing, editing, regrouping, reordering, duplicating or removing a selection. Visibility stays independently adjustable. With a mixed selection, **Unlock** unlocks all and **Show** reveals all.
- **Hide** keeps the layer in the layout and removes it from previews and output. Select it in Layers and click **Show** to restore it. A selection containing hidden members must be shown before dragging.
- Ctrl+Z and Ctrl+Shift+Z undo and redo each operation. Save as YAML to retain the changes. The optional widget fields are `group` (integer 1–999), `locked` and `hidden` (booleans). Older Scry88 builds can reject files with these new fields.

## Moving widgets

Choose how widgets move in the bar above the canvas. Scry88 remembers the choice.

- **Free** (Ctrl+1) puts widgets exactly where you drop them.
- **Guides** (Ctrl+2) catches the edges and centers of other widgets and the display.
- **Grid** (Ctrl+3) shows a grid. Moving and resizing go in even steps, with the chosen **Gap** left between neighbours. Arrow keys move one step and Shift+arrows move 1 px.

While you drag with **Guides**, pink marks show when the gaps to the neighbours are equal, and the widget catches there.

Hold Alt while dragging to ignore guides and grid for that move. Some desktops use Alt+drag to move windows; start dragging first, then press Alt.

**Fit to grid** lines up and resizes the selected widgets, or every unlocked widget when one or none is selected. Widgets with locked proportions keep their size. Undo puts everything back.

## Alignment and spacing

Use the **Arrange** menu to align edges or centers within the selection. With a single group selected, the commands arrange its members. When you select a group alongside other objects, the group moves as one unit. **Align selection to display** moves the entire selection to a display edge or center, preserving internal spacing.

Select at least three objects for **Distribute horizontal gaps** or **Distribute vertical gaps**. The outer edges stay fixed. Available space is divided equally to the nearest pixel. If the widgets cannot fit without overlap, spread them farther apart first. Locked or hidden selections cannot be transformed.

**Set gaps…** puts an exact distance between the selected widgets. **Same width**, **Same height** and **Same padding** follow the topmost widget in the Layers list. **Keep sizes the same** links the selected widgets: resizing one resizes the others, except locked ones.

**Widget background images.** The designer remembers the local file separately from the dashboard. A missing image falls back to the fill. Up to 16 different still backgrounds can be linked to a dashboard. Reuse the same file to share a decoded image. Portable themes omit these images. To move them to another computer include the files in a backup. Hiding private media removes the image but keeps nonprivate readings visible. With **Keep displaying**, use **Hide when the computer is locked** for widgets with sensitive images.

**Dashboard font.** Choose **File → Dashboard font…** to set a family and style for the dashboard. Search by name, choose a weight or italic variant and type your own preview text. **Use widget looks** restores the built-in fonts. Undo and redo work for this change.

**One widget.** Open **All options… → Text and color → System font**. Choose a face to override the dashboard, or **Use dashboard default** to follow it again. Terminals use only fixed-width fonts. Choosing a proportional dashboard font leaves terminals in Mono. Pictures and videos keep the text already in their pixels.

Dashboards and widget files store names only. Missing styles fall back to a regular face in that family when available. Missing families use Sans, or Mono for a terminal. The requested name stays in the file. Install the font and restart Scry88 and the panel service to refresh the list. Older builds that lack system font support cannot read files containing these choices.

**Copy style** (Ctrl+Alt+C) and **Paste style** (Ctrl+Alt+V) pass on colors, font, background and spacing. What the widget shows stays.

**Dashboard colors…** gives the dashboard its own set of colors. Widgets that follow them change together. A color you pick for one widget stays its own.

## Landscape and portrait

Both sides belong to one dashboard and show the same widgets. The first time you turn it, Scry88 arranges the other side for you. After that each side keeps its own places, sizes, wallpaper framing and picture crops, also in the saved file. A widget you add on one side is placed where there is room on the other. **Arrange this side again from the other** in the orientation menu starts over.

## Autosave and crash recovery

After a completed change, the editor schedules a private recovery snapshot within about two seconds. Continuous edits are checkpointed without waiting for a pause. A crash can lose the most recent changes. Drafts contain layout data, framing and the local wallpaper reference. They exclude decoded frames, history and sensor values. Each open editor owns a separate draft under `$XDG_STATE_HOME/scry88/recovery` (normally `~/.local/state/scry88/recovery`).

After an interrupted session, run `python3 -m scry88 design` without a filename or open any layout. Choose **Yes** to restore, **Cancel** to keep the draft for later, or **Discard** to remove it. A dashboard whose wallpaper is on a drive that is not connected keeps its place for it, also when you save. A missing wallpaper in a draft can be replaced with the base color. Use **Save as** to keep a recovered layout. Saving, reverting to the starting state or deliberately discarding edits clears the current draft. Recovery does not overwrite the original layout.

## Backups

Before a save replaces your schedule or a dashboard, Scry88 keeps the earlier version. Open them with **File → Backups…** or **Panel → Backups**. It keeps the 10 newest versions, then the last one of each day for 14 days. **Save a version…** adds one with a name, which stays until you delete it.

Choose a version to see what restoring would change, with pictures of now and then. Check only the files you want and select **Restore…**. Scry88 first keeps a version of how things are now, called “Before restoring”, so you can go back. If that is not possible, for example on a full disk, nothing is changed. A restore that is cut off is undone the next time Scry88 starts.

A backup holds the schedule, its dashboards, and where your wallpapers, pictures and videos are. It does not hold the media, settings from the Panel page, passwords or anything shown in the terminal. Backups are in `~/.local/state/scry88/backups`, readable only by you.

**Export…** writes a version to a `.scrybackup` file for another computer. Check the media you want to include; the size is shown first. Included files are exact copies, with their sound and details such as where a photo was taken. A file holds up to 2.1 GB of media. **Leave out personal details** replaces your own texts and names, also those of drives and data programs, and leaves out fonts, app names, player names and all media. On the other computer, use **Import…**, then restore from the list. To share a design with others, use a [portable theme](#portable-themes).

## Dashboard check

**File → Check dashboard…** checks the open dashboard together with its schedule, also before you save. **Panel → Check dashboards…** checks what is saved. It finds:

- sensors this computer does not have, with similar ones to choose from. **Swap sensors** uses them for the whole schedule
- pictures, videos and wallpapers that are missing or cannot be shown
- text under 12 pixels high, and terminals with very short lines
- widgets that cover each other. Groups, and small widgets on a larger one, are not reported
- a terminal that stays visible while your screen is locked

If something is meant to be that way, select **This is intended**. **Send to panel** never waits for this check, but tells you if something on the dashboard cannot work.

## Local themes

Open **Themes** (Ctrl+T) to browse the built-in themes and your own saved copies as pictures. Example readings fill in sensors this computer lacks. **Save my dashboard as a theme** stores a named snapshot of the editor including a private reference to the current wallpaper and crop. **Use this theme**, or a double-click, replaces the working dashboard in one undoable step. To keep your old dashboard as well, choose **File → Save as** before **Send to panel**. Editing a theme leaves the library copy unchanged.

Local copies live under `$XDG_DATA_HOME/scry88/themes` (normally `~/.local/share/scry88/themes`). **More** holds Duplicate, Share, Export and Delete. Delete removes a local snapshot and its association, leaving the wallpaper file intact. Keep the original wallpaper accessible for playback and undo.

**Import → Dashboard file** validates a dashboard before saving a new copy. **More → Export dashboard file** shares the layout, colors, labels and sensor IDs. Review those before sharing. Media files and their paths stay local. Pictures use the background color. It does not load wallpaper or launch a decoder while browsing.

## Portable themes

1. Open **Themes** and choose **Save my dashboard as a theme** to capture the layout, wallpaper and framing. Select that saved theme.
2. Choose **More → Share theme** to create a `.scrytheme`. Choose **Yes** to include the wallpaper or **No** for layout only. Scry88 removes location, camera details, comments, other metadata and audio from the exported copy, also notes inside H.264, H.265, AV1 and MPEG-2 video. Your own file is not changed. Cropped-out areas of the picture stay in the file, so check it before sharing. A file that cannot be cleaned is refused. Check labels and sensor IDs too.
3. On the other computer choose **Themes → Import → Shared theme**, name the local copy and approve media only from a trusted source. Select **Use this theme**.

Bundles support one wallpaper up to 128 MiB, including supported animations and videos. Playback of video requires FFmpeg. Media is streamed in 128 KiB chunks into `$XDG_DATA_HOME/scry88/assets` (normally `~/.local/share/scry88/assets`). Identical files with the same extension share one stored copy. Deleting a theme leaves assets available for other layouts, undo and recovery. Automatic removal of unused assets is pending.

## Several displays

Connect a second panel, then open **Panel → Displays…**. First choose the panel that is your main display, then add the other one. Each display can

- show the same dashboards as the first, or its own schedule
- hang another way round, using the arrangement you made for that side
- have its own brightness and hide private content at all times
- be turned off without affecting the others

Scry88 knows a panel by its serial number, so you can plug it in anywhere. Some panels have none. They are known by their USB socket, and the window says so. **Show its name on it** helps to tell equal panels apart. A display never shows another display's content: if its own panel is missing, it waits.

Sound comes from the main display only. Up to four displays share the work of moving pictures. Two or more displays have only been tested with simulated panels so far.

## Data from other programs

Open **Panel → Data from other programs**. Nothing in this window is on until you choose it.

**Programs on this computer** lists programs that offer readings or jobs, such as a render or a backup. Tick one, then add its readings from the widget wizard, or use the **Jobs** widget. Programs cannot change anything in Scry88. How to write such a program is in [Data interface](data-interface.md).

**Online and home sources** can be added one by one:

- **Weather** from Open-Meteo, for a rough location you enter
- **Home Assistant**, for the entities you name
- **3D printer**, through OctoPrint
- **UPS**, through Network UPS Tools
- **Server check**: whether a web page answers

Before you turn one on, Scry88 shows which address it contacts, how often, and what it sends. **Test** asks once. Keys are kept in your desktop's password store. After you change an address, enter its key again. Without encryption (`http`), Scry88 only talks to your home network.

A small separate service does the asking, so the display itself stays offline. It exists only while a source is on. If you uninstall Scry88, turn your sources off first.

When a source does not answer, the last reading stays until it is too old, then shows **No news**. A refused key shows **Error**, and Scry88 waits an hour before trying it again.

## Packs

A pack (`.scrypack`) holds several themes and widgets. **Themes → Import → Pack…** first shows what is in it, which sensors it reads, whether it has private places such as a terminal, its pictures, license and review. Nothing is stored until you choose **Install**, and your dashboards and panel stay as they are.

**Installed packs…** removes a pack. Themes you changed stay, and so do wallpapers that a dashboard uses. How to make one is in [Shared packs](gallery/README.md).

## Adding widgets and changing their look

Click a card under **Add a widget**, or drag it to a spot on the canvas. New widgets copy the look of the ones already there. Click a widget to see its options on the right:

- **Style** has ten one-click looks, one for each built-in theme: Simple, Minimal, Glass, Daylight, Pastel, Neon, HUD, Racing, Retro and Detailed. Choose **Selected** or **All widgets** first. A look changes colors, borders and font, never the content, position or size. Locked widgets are skipped. Accent color and opacity are below.
- **Data** chooses the reading, label, position and size. The label follows the reading until you type your own. Your own label stays, and so does an empty one. For a bar, gauge or graph, turn off **Show value** to keep only the label and picture, for example RAM above a bar. Turn off **Show bar** (or gauge or graph) to keep only the number. **Clock**, **Date** and **Date and time** are separate widgets. Use **Data → Text alignment** to align the text in any of these widgets. New **Date and time** widgets center the date above the time. Widgets with a time also have **Time format**: 24-hour, 12-hour or **App setting**, which follows **Clock and temperature** on the Panel page. Two clocks on one dashboard can use different formats.
- **All options…** opens every setting, described next.

Zoom with the buttons at the bottom right, Ctrl+wheel, or Ctrl+plus and Ctrl+minus. Ctrl+0 fits the dashboard in the window. Delete removes the selected widgets.

## Clocks, timers and reminders

**World clock** shows the time in another place. Choose it under **Time zone** on the **Data** tab, or type a name such as `Europe/Rome`. **Countdown** counts to a date and time of this computer. Set them under **Counts down to**, on the **Data** tab or under **All options… → Content**. Type them, open the calendar, or use **Quick choices** such as **In 1 hour**. It shows days, hours and minutes, then seconds on the last day, and **Time's up** at the end. Change the **Label** to name the event.

Four stopwatches, four timers and a Pomodoro timer can be added as widgets. Start, pause and set them with **Timers and reminders…** on the **Data** tab or the **Panel** page. They keep counting while the window is closed and while the computer sleeps, and make no sound.

**Reminders** lists what is next. A reminder stays marked for an hour after its time. Your texts are in `~/.config/scry88/timers.json`, not in the dashboard, and are not part of backups or shared themes. If a newer or damaged file cannot be read, Scry88 keeps it as `timers.json.unreadable` before saving a new one. It does the same for the lists of online sources and displays.

**Calendar** shows this month. It does not read your calendar accounts.

## More readings

- **Cores** draws one bar for each processor core.
- **Programs** lists the programs using the most processor time, with their memory. Programs of the same name are added together.
- **Network** is a graph of download speed. Its top is 20 MB/s until you change it.
- Batteries offer charge, power and time left. Drives offer free space, and health if UDisks can read it. Health is asked for every ten minutes and never wakes a sleeping drive.
- **Power · sum of measured parts** adds the parts that report their use. The whole computer uses more.

Only readings your computer has are listed. Reminders and Programs count as private, so they disappear with your other private widgets.

## All widget options

Start a new dashboard from a layout that has room, or edit a widget in the full example.

    python3 -m scry88 design examples/landscape.yaml
    python3 -m scry88 design examples/styled-16.yaml

**File → Build a custom widget…** (Ctrl+N) starts a new one. Double-click a layer in the list or choose **All options…** to work on an existing widget. The preview uses local readings, so an unavailable source displays a dash. Cancel discards the draft. Apply commits one undoable edit. Save the dashboard separately with Ctrl+S.

1. **Content.** Choose Automatic, Value / clock, Radial gauge, Progress bar, History graph, Text, Video playlist, Photo slideshow or Terminal. Type part of a device name and select a result. Choose the range in the sensor's native units. For example, set GPU power to a maximum of 300 for a 300 W scale. The warning color replaces the accent at and above the chosen threshold. Zero disables the warning. A graph starts with one point and fills with real readings, including gaps for missing values.
2. **Text and color.** Start from any of the ten looks, or Midnight, Frost, Terminal or Ember. Choose a system font or use Sans, Mono or Serif in regular or bold, value size limit (auto fit by default), alignment, independent text opacity, and accent, value, track and alert colors. Numeric gauges center their text. The fixed font allowlist uses DejaVu files installed on the system.
3. **Background.** Choose **Still image → Choose image…** for a centered, cropped JPEG, PNG, WebP or still GIF behind the widget. Choose **Move and zoom…** to drag the picture and zoom with the wheel or slider. **Show text and graphics** keeps a snapshot of the widget in place while the image moves underneath. Uncheck it to see just the background. It starts off for photos and videos. Terminal text is never captured. **Fit** shows the whole image, **Fill** restores the centered crop and **Center** keeps your zoom. Select **OK**, then **Apply**. Widgets can share a picture and keep different framing. **Remove** restores the normal fill. Only the panel wallpaper supports animation as a background. Video and photo widgets still show their content over the fill. Widget opacity affects the complete widget. Fill opacity affects only the background. Choose flat, horizontal or vertical fill, colors, corner radius, padding, shadow and border width, opacity and color. The shadow is inset in the widget bounds. For floating text, set fill opacity, border width and shadow to zero.

4. **Scale.** Lowest and highest value for bars, gauges and graphs, another unit, colors by value, and how often the widget may change. Each color applies above its number, and the highest one that fits wins. The alert goes ahead of all of them.

**Sample data** under the preview shows made-up readings. Move the slider to see how the widget looks at any value. If something is wrong, the control that needs attention is outlined and the reason is below the preview.

### Presets and widget files

**Presets and files** in the same window keeps a widget as a preset for later, and saves or opens a widget file (`.scrywidget`). You can also open one with **File → Open widget file…**. If your computer lacks the sensor, Scry88 asks which one to show instead and keeps the design.

A widget file is short, readable text. [This example](../examples/gpu-temperature.scrywidget) is a GPU temperature gauge. **Show as text…** displays the same for the widget you are working on. You can change it there, and mistakes are explained with their line.

| Entry | Meaning |
|---|---|
| `name`, `version` | A name, and `1` |
| `size` | `width` and `height`, 64 to 1920 |
| `sensor` | A name that fits any computer, such as `cpu.load`, `cpu.temperature`, `memory.used`, `disk.used`, `gpu.load`, `gpu.temperature`, `gpu.memory`, `gpu.power`, `gpu.fan`, `network.download`, `network.upload`, `battery.charge`, `time`, `date` or `text`. A name from the sensor browser also works |
| `display` | `type` is `radial`, `bar`, `graph`, `number`, `text` or `auto`. Optional: `minimum`, `maximum`, `unit`, `samples`, `show_value`, `show_graphic`, `clock` |
| `style` | Optional: `background` (a color or `transparent`), `opacity`, `foreground`, `accent`, `font`, `radius`, `border`, `shadow` and the other choices from the window |
| `thresholds` | Up to 8 of `above` and `color`, lowest first |
| `alert` | `at` and `color`. Applies from that value on |
| `refresh` | Milliseconds between changes, kept between 500 and 60000. The performance mode sets how often readings are taken |

Widget files cannot contain programs, addresses, file names or pictures, and unknown entries are refused.

### Widget dimensions

In **Content → Size preset**, choose Mini (96 × 96), Small (160 × 160), Square (240 × 240), Standard (300 × 240), Large (440 × 440), Wide (448 × 252), Tall (252 × 448), Full width, Full height, Half screen or Full screen. Each widget can have its own dimensions. Type any width and height from 64 pixels up to the canvas bounds. **Lock proportions** is saved per widget. Toggle it under **Data** or in All options to keep the current shape while dragging any corner or typing dimensions. For a temporary lock, hold Shift while dragging a corner. A selection containing a locked ratio scales proportionally as a group. Picking a different preset updates the locked ratio. The editor moves an enlarged widget inward if it would extend past the edge. Check for overlap before saving.

**Reset** gives the widget the look of your other widgets again, with its scale settings, opacity and framing back to normal. It keeps the size, position, type, label, sensor and local file. Cancel discards the draft, or apply and use Undo to restore the previous widget.

### Videos and photos

Add a **Video** or **Photo** widget, then choose what it shows under **Files**:

- **Add files…** accepts one or many files. Drag them in the list to change the order.
- **Use a folder…** shows everything in that folder, sorted by name. New files are picked up on the next round. Subfolders are not included.
- **Play in random order** plays every file once before repeating.
- **Show each for** sets how long each photo stays, from 1 second to a day. Animated images in a video playlist stay for 10 seconds.

![Choosing photos](images/playlist.png)

A single video loops without a pause. In a playlist, the last picture stays on screen while the next video opens. A file that cannot be shown is skipped. If a folder or drive is missing, Scry88 looks again every 30 seconds. A list holds up to 500 files.

Videos can be MP4, M4V, MOV, MKV, AVI, WebM, GIF, animated WebP or APNG. They use the installed FFmpeg and play silently at up to 12 frames per second. Photos can be JPG, PNG, WebP or GIF. **Fit entire frame** shows the whole picture, **Fill and crop** fills the widget, and **Stretch** changes its shape. Set padding and border to zero for edge-to-edge pictures. The same position and zoom apply to every file in the widget.

Use **Move & zoom…** after selecting a file. Drag the picture inside the outline and scroll or use the 1–800% slider. Center keeps your zoom, Fit shows the entire clip and Fill crops to the inner frame. Pause helps position a moving subject. Photos hold still while you do this. Click OK to preview the crop, then Apply. Position and zoom are saved per widget, so two copies can show different parts of one clip without running another decoder. The renderer only samples the visible area at high zoom.

A dashboard can hold two different video widgets and four different photo widgets, in addition to wallpaper. Duplicate a video layer for synchronized views with independent framing and sizes. Visible copies share one isolated decoder per file. Hidden layers alone keep no decoder running. Decoded widget frames are limited to 960 pixels on the longest side and 518,400 pixels in area. Larger widgets scale up that image.

Try **File → Import widget…** with `examples/video-widget.yaml`, then edit the layer to link your own file. Video paths stay in private per-layout bindings under `$XDG_CONFIG_HOME/scry88/clips` (normally `~/.config/scry88/clips`). Moving the YAML manually or sharing a bundle requires relinking the clips. Portable bundles include only the optional wallpaper asset. A widget without its files shows **Choose video** or **Choose photos** while other widgets keep working.

The File menu imports or exports one widget as a single-widget YAML document. Try examples/cpu-gauge.yaml. An imported widget is positioned in available space or centered on top when no gap fits. Drag to adjust. Only the reference to the sensor travels, never its readings, the wallpaper or any program. Older unstyled layouts continue to render as before. Earlier development versions will reject the optional style field, so keep a copy when editing an old layout.

The graph window is 5–120 readings at approximately one sample per second. Active graphs share a bounded 120-point ring per distinct source. No graph history is written to disk or put in undo snapshots. A standalone PNG export from the command line has only a single observation. Use **File → Save picture** after a graph has populated to capture a longer trace.

## Panel status

The dot at the lower left shows what the panel last confirmed. Point at it for details, or click it to open the Panel page.

| Status | Meaning |
|---|---|
| Panel live | The panel accepted the dashboard named in the details |
| Simulator | Playback runs without a panel. Nothing is on the real screen |
| Screen off | You, the schedule or your sleeping desktop turned it off |
| Safe mode | Your dashboard could not be shown, so a simple one is. See [Safe mode](#safe-mode) |
| No response | The program that draws the panel has stopped. Turn the background display off and on |
| Reconnecting | The panel does not respond. Scry88 keeps trying |
| Panel running | An older background service that does not report details. Restart it |
| Not running | Nothing is being sent to a panel |

The version is shown below the dot, on the Panel page and by `scry88 --version`. Include it when you report a problem.

## Safe mode

If your dashboard or schedule cannot be opened, or the display stops three times in a row, the background display shows a simple built-in dashboard with the time, processor and memory. Your files are not changed.

The Panel page shows the reason and two choices:

- **Try my dashboard again** opens it once more. A damaged file is also checked every 10 seconds, so repairing it is enough.
- **Restore last working version…** puts back the schedule and dashboards that last ran on the panel for at least a minute. The files it replaces are kept in `~/.local/state/scry88/safety/replaced`.

Without a desktop, run `scry88 restore`. Videos, photos and wallpapers are not part of the saved version. Safe mode applies only to the background display.

## Alerts

A banner appears across the top of the panel when something needs attention. Open **Schedule → Alerts** and choose **Add alert…**. Start from an example, such as a hot graphics card or a nearly full drive, then change it. The limits are examples. Check what is normal for your computer. Then choose **Save and use on panel**.

| Setting | Meaning |
|---|---|
| Starts at, Ends at | The alert ends only once the reading passes **Ends at**, so a reading that wavers does not flash. Temperatures are always in °C here |
| For at least | How long the problem must last first. Any gap in the readings starts this time again |
| Stay on screen at least | The shortest time the banner is shown |
| Wait before repeating | How long the same alert stays quiet after it ends |
| Keep it on screen until I dismiss it | Stays even after the problem is over |

The preview runs your alert over a made-up reading and colors the times it would be on the panel.

- With several alerts, the most important is shown with a count of the others.
- **Panel → Alerts → Dismiss** hides the banner. It changes no reading, and the alert can return after it has cleared.
- If a sensor stops giving readings, a high or low alert ends after 30 seconds. Use **A sensor stops giving readings** to be told about that.
- **An app is no longer running** needs to see the app running first. Linux does not tell Scry88 whether it crashed or you closed it. Names are compared by their first 15 characters.
- **The network connection is lost** means Linux has no route to other networks. It does not test the internet.
- Alerts pause while the screen is off or safe mode is showing.

**History…** lists the last 50 alerts. They are kept in `~/.local/state/scry88/alerts.json`, only on this computer. Alerts cannot run commands. Versions of Scry88 before this feature cannot open a schedule that contains alerts.

## Show, hide and switch by itself

**One widget.** Open **All options… → When to show**. Choose **Show only when the computer is locked** or **Hide when the computer is locked**. Panel privacy settings take priority. For other conditions, choose **Show only when…** or **Hide when…**, then a condition. The designer always shows the widget so that you can edit it, and the layer list says **Shows by itself**. **Hide** still hides it completely. A widget that is away is not drawn, its sensor is not read, and its video is not decoded.

**A whole dashboard.** Open **Schedule → Switching** and choose **Add rule…**. The first rule in the list that applies wins, so put the most important at the top. Then choose **Save and use on panel**.

| Condition | What it looks at |
|---|---|
| Music or video is playing | Any player that supports the desktop's media controls. Titles are not read |
| An app is running | The name of the program. Never its window title or arguments |
| A reading is high, or low | A sensor, with a start and an end so that it does not flicker |
| A sensor gives no reading | A sensor that is missing for 5 seconds |
| The computer is not being used | Idle time, where the desktop reports it. GNOME does. KDE Plasma on Wayland does not, and the window says so |
| The screen is locked | The desktop's lock state |
| It is a certain time | Days and times. Overnight times belong to the day they start on |
| An alert is showing | An alert that has not been dismissed |

The panel decides in this order: screen off, a dashboard you chose for a while, switching rules, set times, then the usual order. Alert banners appear on any of them. **Panel → Show another dashboard for a while** makes that choice for up to a day, and **Back to automatic** ends it. The Panel page gives the reason for what is showing. A rule must apply for 3 seconds first, and a dashboard stays for at least the time you set. Conditions never turn the screen on.

Music, lock and idle conditions need `python3-dbus`. Versions of Scry88 before this feature cannot open files that use it.

## After an update

A Scry88 window that is open during an update stays the old version, also when you close it to the tray and open it again. **Restart to update** then appears at the lower left. If the open window is older than that button, opening Scry88 from the menu offers to replace it. It asks about unsaved work as usual and opens the new version. The panel display is a separate program and does not need the window.

## Music

**Now playing** shows the title, artist, album, cover and progress that media players and browsers report to your desktop. It needs `python3-dbus`. With **Any player**, it shows the one that began playing last, then paused ones. You can also choose one player under **Data → Player**. If that player is closed, the widget says **Nothing playing**.

Covers appear only when the player offers them as a file on this computer. Scry88 never downloads anything, so players that give a web address, such as Spotify, show a note symbol instead. Letters missing from the standard font are drawn with another installed font.

**Sound levels** shows frequency bars or a level meter. Choose what it follows under **Data → Listens to**. Until then it stays off. The choice applies to every sound levels widget on this computer and is not part of the dashboard. It needs `parec` from `pulseaudio-utils`. Scry88 reads only the output itself, never a microphone, and stops if the sound system offers anything else. Nothing is recorded. While the widget is visible, the sound output cannot go to sleep.

Both stop within about three seconds when they are no longer visible. Dashboards with these widgets do not open in older versions of Scry88.

## Privacy

**Panel → Privacy** decides what other people can see on the panel. Changes apply within a second or two, without saving a schedule.

- **Hide private content now** hides it until you turn it off, also after a restart. The tray menu, Ctrl+Shift+H in the Scry88 window and `scry88 privacy on` or `off` do the same. You can give that command a keyboard shortcut in your desktop's settings.
- **When my computer locks** offers **Keep displaying** (the default), **Follow widget settings**, **Hide private widgets**, **Show only the date and time** or **Turn the panel off**. The panel returns by itself when you unlock. Scry88 checks your desktop's lock state once a second, which needs `python3-dbus`. If it cannot tell, the panel acts as if the computer were locked. GNOME, KDE Plasma, Cinnamon, MATE and Xfce report their lock. Some lightweight desktops, such as Sway or i3, may not. There Scry88 trusts an “unlocked” answer only after it has seen a lock reported. The terminal is hidden while locked unless you allow it below. Alerts do not appear while the panel is off.
- **Show my wallpaper behind the clock** puts the dashboard's wallpaper behind the clock screen, slightly darkened. It is off at first, because anyone who can see the panel can see the picture. A video keeps playing, without sound, and uses about as much processor time as on the dashboard. Without a wallpaper, or when Scry88 cannot tell whether the computer is locked, the clock keeps its own background.
- **Let my terminal stay visible while locked** is off at first and asks before it turns on. It works with every lock choice except **Turn the panel off**, and never changes that choice. With **Show only the date and time**, the terminal keeps its place and the clock uses the space beside it. If there is too little space, the terminal moves to the end of the panel and may shrink. The same choice is in a terminal widget's **All options… → While locked**, which also tells whether your terminal is shared yet. There it is saved with the widget, so Cancel undoes it. It applies to all your terminal widgets at once. Anyone near the panel could read your terminal while you are away, but cannot type into it. It applies only to a terminal you share, and only while Scry88 is sure the computer is locked. **Hide private content now** always hides it. The permission belongs to this computer, so a dashboard from someone else cannot turn it on.
- **Follow widget settings** applies each widget’s lock visibility rule. Public media, sound and wallpaper can continue. Private widgets and protected personal data stay hidden, and so does the terminal unless you allow it. If lock detection fails, only the clock appears until detection recovers. Manual privacy can still restrict the display further. Before downgrading, select a lock option supported by the older version.
- **When hidden manually** offers your dashboard without its private widgets, only the date and time, or nothing.

These are private: the terminal, always. Pictures, videos, music details, sound levels and the wallpaper, unless you allow them. Any widget you mark with **All options… → When to show → Private**. Labels and text widgets are not private unless you mark them, so check them for names. A dashboard or theme from someone else can add private widgets but cannot show more than you allow. While private, only critical alerts appear, without their name or reading.

The page shows only the boxes that matter for your choices.

**Preview privacy…** compares the normal dashboard with a simulated lock or manual privacy. Choose a dashboard and use **Refresh readings** to sample current conditions. Media is silent. Live readings and the time spent in a condition can differ from the actual panel.

**Customize clock…** changes the privacy clock without changing any visibility choices. Choose Minimalist, Digital, Analog, Luxury watch or Custom font. The clock follows the app’s 12/24-hour setting. Analog hands move once per minute. Adjust size, date and dial color, time color and dimming. Check portrait and landscape before saving. Reset restores the default appearance after you save. To use this clock when locked choose **Show only the date and time**. With **Follow widget settings**, your dashboard keeps its own time widgets.

The settings are in `~/.config/scry88/privacy.json`. If that file is damaged, the panel shows only the date and time until you change a setting. `scry88 display`, which sends one dashboard directly, does not follow these settings.

## Screen care

**Panel → Screen care** has four optional settings:

- **Never brighter than** limits every brightness, including ones you set by hand.
- **Dim to … after I am away** needs a desktop that reports idle time. GNOME does. KDE Plasma on Wayland does not, and the page says so. Use **Schedule → Brightness** there.
- **Move the picture by a few pixels now and then** shifts it by up to 4 pixels every two minutes, less where text would be cut off.

- **Keep the panel on when my monitor turns off** is off at first, so the panel goes dark with your monitors. When it is on, the panel still turns off when the computer sleeps, at the times in your brightness schedule, and while locked if you chose that under **Privacy**. Those choices also decide what others can read on the panel while you are away. The panel then uses as much power, processor time and screen life as when you are at the computer, so consider dimming too. Version 1.0.2 and older hide private content if they find this setting, so turn it off before going back to one.

The first three only lower the brightness or move the picture. None of them turns on a screen that you or the schedule turned off.

## Sound of video widgets

Sound is off by default. To turn it on, select the video, open **Data** on the right and check **Play sound**, then set the volume. The same controls are under **All options… → Content**, where **Listen** plays it while you adjust. Uncheck **Play sound** to mute it. The same slider position sounds the same as in your desktop's volume mixer, where the panel appears as **Scry88** while a video plays.

When you accept video settings with **Play sound** checked, playback continues in the designer. Choose **Send to panel** to save the setting and let the panel play the audio after the designer closes. It stops when the screen is off, the widget is away or another dashboard is showing. A video shown twice plays once, at the louder setting. Two different videos play together. The simulator and moving wallpapers are silent. If you hear nothing, install `pulseaudio-utils` (`libpulse` on Arch).

## Performance and problem reports

Choose how much Scry88 may do under **Panel → Performance**:

| Mode | Moving pictures | Readings | Decoded size |
|---|---|---|---|
| Eco | 8 a second | every 2 seconds | two thirds, but full for a video wallpaper that fills the panel |
| Balanced | 12 a second | every second | full |
| Performance | 24 a second | twice a second | full |

Still dashboards are only sent when something on them changes, in every mode. Privacy, screen power, switching rules and requests are checked at least once a second. An alert follows the readings, so Eco can notice one a second later. **Slow moving pictures down while the computer is busy** lowers the rate step by step, never below 4 a second, and raises it again when there is room.

**Panel → Performance → Show** measures every two seconds while the section is open. Closing it, leaving the page or minimizing the window stops the measuring.

- **Pictures per second** is how often the picture really changes. Moving pictures aim for the rate of the mode you chose. A still dashboard only changes with its readings.
- **Skipped pictures** counts moments when a moving picture came too late.
- **Media decoders** are the separate programs that open videos, photos and moving wallpapers.
- Memory shared by several programs is divided between them.

**Create report…** collects details that help solve a problem and shows you all of them. Nothing is sent. Choose **Copy** or **Save…** to share it yourself. The report holds versions, counts and fixed descriptions. It has no file names, labels, sensor names, terminal text, pictures, user name or computer name. An error is only named by its type, so add your own description. In a terminal, run `scry88 report`.

## Keyboard, text size and screen readers

- **Alt+1** to **Alt+4** open Design, Themes, Schedule and Panel.
- **Tab** moves between controls. The focused one has a visible outline or highlight.
- On the canvas, **Page Up** and **Page Down** select a widget, arrow keys move it and **Delete** removes it.
- In the terminal, Tab belongs to the shell. **Ctrl+Shift+Tab** leaves it.

Text follows your desktop's font size when Scry88 starts, up to 160%. In a narrow window, the menus at the top show only their icons. Controls have names for screen readers. The picture of the dashboard itself is not described.

## Terminal

The panel has no keyboard or touch input, so you type in a window on your computer and the panel shows the same screen.

1. Add a **Terminal** widget and make it as large as you like. Its size and text size set the number of columns and rows. Change the text size under **All options… → Text and color → Text size**.
2. Choose **Open terminal**, or double-click the widget. `scry88 terminal` opens it from a shortcut or script.
3. Turn on **Show on dashboards** in the terminal window. Every new terminal starts private. When sharing is off, the widget disappears and the background shows through.
4. Choose **Send to panel** once. After that the panel follows what you type.

Closing the terminal window keeps the terminal running but takes it off your dashboards. Tick **Keep showing when this window is closed** first to leave it on the panel. If your desktop has a tray, it also keeps running when you close the main window. Quitting Scry88 ends it, and asks first if a program is still running. All terminal widgets show the same terminal.

Copy with Ctrl+Shift+C and paste with Ctrl+Shift+V. There is no scrollback, so use `less` for long output. Characters missing from the DejaVu font, such as Chinese or Japanese, appear as boxes.

**Privacy.** Anyone who can see the panel can read the terminal. While it is showing, an amber **Hide terminal** button stays at the lower left of Scry88 and in the tray menu. It stops sharing and leaves the terminal running. If cleanup fails, Scry88 warns you and retries. Sharing permission expires three seconds after the last renewal, then the running panel clears the text on its next refresh. The terminal is also hidden while your screen is locked, unless you allow it under **Panel → Privacy**, and whenever Scry88 loses track of whether it is locked. It returns only once your desktop confirms the screen is unlocked. If your desktop cannot report this at all, Scry88 asks before showing the terminal. A panel that is unplugged from USB but still has power may keep its last picture. The text is kept in memory in a file only your account can read, and Scry88 tries to remove it when sharing stops.

**Safety.** A widget holds no command and cannot start anything. A dashboard or theme from someone else can only show the terminal you opened yourself.

## Editor and sensor browser

    python3 -m scry88 design examples/monitor-16.yaml
    python3 -m scry88 sensors

There is no limit on the number of widgets. A dashboard file can be up to 256 KiB, which is room for several hundred. More widgets take a little more processor time. Older Scry88 versions refuse files with more than 16. Click a widget to expose its four resize handles. Drag inside to move. With the canvas focused use the arrow keys or Shift+arrows for 10 pixels. Raise or lower a layer, duplicate with Ctrl+D, undo with Ctrl+Z and redo with Ctrl+Shift+Z. History holds 40 steps of layout data, never a stack of decoded pictures. Save as a new layout before closing.

In **Data → Shows**, type part of a reading name or sensor ID to filter the list. Press Enter to choose the highlighted reading or Escape to cancel.

Select a widget and choose **Data → See live readings…**. Filter by device or reading and double-click a row. Rest the pointer on a name to see its source ID, which the filter also finds. The browser lists detected Linux hwmon temperatures, power and fan speeds, network interfaces, CPU cores, memory, storage, uptime and NVIDIA telemetry where nvidia-smi is available. Sampled rates need two observations. A dash means there is no current value. The **Status** column distinguishes **Live** (including a real zero), **Sampling** (waiting for a reading or a second network counter) and **Stale** (the editor has not received a fresh batch for four seconds, or six for a GPU). The browser hides stale values. For hardware monitor, network and disk inputs, **Missing**, **Access denied** and **Invalid** identify specific read failures when available. Other failures show **Unavailable**. Cached NVIDIA readings age from the original query, even when the browser refreshes. **Unsupported** means the GPU explicitly reports that it does not provide this metric. A read failure creates a gap in a graph. If the NVIDIA tool stops responding, its readings disappear after about six seconds and the rest of the dashboard keeps running. Use **Sensor swaps** in the browser to open Schedule without changing your widget or saving the schedule. Choose **Add swap** and check the units before applying a replacement. The editor samples selected sources together once a second and samples the broader list while browsing. Sensors can differ across machines. Recheck the ID when hardware changes. The numbered GPU index and same-name device ordinal are not immutable hardware IDs.

## Framing stills and motion

Choose **Wallpaper → Choose wallpaper…** and select a trusted local PNG, JPG, WebP, GIF, APNG, MP4, MOV, M4V, MKV or WebM. Codec support depends on the installed Pillow and FFmpeg builds. Drag the picture inside the outlined area. Zoom with the slider or mouse wheel. **Fill** covers the screen, **Fit** shows the entire image with dark margins, and **Center** keeps the zoom. Turn on **Show widgets** to check placement. Use **Pause** for motion, then OK. **Wallpaper → Move and zoom…** adjusts it again. **Wallpaper → Opacity** fades a picture or video toward the dashboard's background color, so widgets are easier to read. At 0% it is not drawn, and the panel does not decode it. The setting belongs to the dashboard, covers both orientations and travels with themes. Scry88 1.0.1 and older cannot open a dashboard with a faded wallpaper; set it back to 100% first. **Remove wallpaper** returns to the background color. Use **Save as** to persist the chosen framing.

A private mapping in the XDG configuration directory under scry88/wallpapers associates the absolute layout filename with its media path and crop. It applies in the designer, preview and explicit display command. Moving the YAML breaks the association. The YAML itself cannot select a media file. Passing --wallpaper overrides the mapping with centered Fill. Save picture captures the current displayed frame. A wallpaper video loops without sound at up to 12 frames per second. Image animation has a minimum frame duration of 1/12 second and may play slower than the original. Only video widgets can play sound.

Use only trusted local files. Playback needs /usr/bin/ffmpeg and /usr/bin/ffprobe. No network feeds, playlists or remote wallpaper URLs. For low memory, start with 1920 × 480 or 480 × 1920. For uncropped photos choose a source with room to pan. Very large files are downsampled before framing and deep zoom may soften edges. Stills above 32 MP and animated images above 8 MiPixels are rejected.

 The same renderer provides the preview and hardware image. Rotation 90 is the known landscape mounting, 270 inverted, 0 portrait and 180 inverted portrait. Change rotation in YAML within the same aspect, or start with the other example when changing aspect. Selection outlines are editor-only.

## Follow the computer's lights

Widget colors can move with a lighting program's spectrum. Create `~/.config/scry88/lights.json`:

    {"follow": true, "settings": "~/.config/spectrum-rgb/config.json"}

The settings file needs `hue_start`, `hue_end`, `cycle_seconds` and `wave_spread`. The lighting program must take its phase from the monotonic clock divided by `cycle_seconds`. Colors change four times a second, only on the panel. The saved dashboard keeps its own colors, and they come back when `follow` is `false`. Colors by value and warnings still apply. Turning off movement also stops this.
