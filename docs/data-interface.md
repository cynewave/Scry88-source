# Data interface, version 1

Any program of yours can show readings and jobs in Scry88. It writes one small JSON file. Scry88 reads it. There is no network port, no library to install and nothing to keep running.

## Send data

1. Write your file next to its final place, then rename it. The final place is `$XDG_RUNTIME_DIR/scry88/data/NAME.json`. Create the folders `scry88` and `data` with mode 0700 if they are missing.
2. In Scry88, open **Panel → Data from other programs → Open…** and tick your program.
3. Add a widget. Your readings are listed as `data.NAME.ID`, a job's as `data.NAME.ID.progress` and `data.NAME.ID.state`. The **Jobs** widget shows all jobs of all programs you ticked.

```json
{
  "format": "scry88-data",
  "version": 1,
  "producer": "studio",
  "name": "Studio",
  "sent": 1798300000,
  "expires": 30,
  "values": [
    {"id": "fps", "name": "Frames per second", "value": 59.9, "unit": "fps"},
    {"id": "encoder", "name": "Encoder", "error": "No answer"}
  ],
  "jobs": [
    {"id": "render", "name": "Holiday film", "state": "running", "progress": 40, "detail": "Scene 4 of 10", "ends": 1798300600}
  ]
}
```

| Field | Rule |
|---|---|
| `producer` | The file name without `.json`: up to 32 small letters, digits, `-` and `_` |
| `sent` | When the data was true, in seconds since 1970. More than a minute in the future counts as expired |
| `expires` | Seconds until the data is too old, from 2 to 604800. Send again well before that |
| `error` | Optional. Your program has a problem. All its readings show **Error** |
| `values` | Up to 32. Each has an `id` and either a `value` (a number, or text of up to 80 characters) or an `error`. `unit` has up to 8 characters. Values with `%` can be drawn as bars |
| `jobs` | Up to 16. `state` is `waiting`, `running`, `done`, `failed` or `cancelled`. `progress` is 0 to 100. `detail` has up to 80 characters. `ends` is the expected end in seconds since 1970 |

Ids are unique in one file. Unknown fields, line breaks, NaN and files over 64 KiB are refused as a whole, and the reason appears in the same window.

Scry88 looks at most once a second and reads a file only when it has changed. Writing more often does no harm and shows nothing extra. After `expires`, readings show **No news**, and unfinished jobs turn grey.

## What it cannot do

A file only holds data. It cannot name a path, address or command, change a dashboard or start anything. Links, pipes, files of other users and files that others may write are refused. Which programs you trust is stored on your computer only, never in a dashboard, theme or pack. All data from other programs is hidden in private mode.

## Examples

- [`render_job.py`](../examples/render_job.py): progress, completion, failure and cancellation of a job.
- [`container_status.py`](../examples/container_status.py): names and health of containers. Scry88 itself never talks to Docker.

## Versions

New optional fields come with a new version number. Scry88 says so when a file needs a newer version. How long old versions keep working is in [Compatibility](compatibility.md).
