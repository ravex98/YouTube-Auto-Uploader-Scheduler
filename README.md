# YouTube Studio Bulk Uploader & Scheduler

Automates uploading and either **Scheduling** or **Publishing (`Public` / `Unlisted` / `Private`)** all numbered videos in `Videos/` using Brave, Chrome, or Edge over CDP — keeping your login saved inside `browser_profile/`.

## Folder Structure

```
YT_Auto_Uploader/
├── Videos/
│   ├── 1.mp4
│   ├── 2.mp4
│   └── 3.mp4
├── title.txt
├── uploader.py
├── requirements.txt
└── browser_profile/   (created automatically on first run)
```

## `title.txt` Format

One video per line (`line 1` → `Videos/1.*`, `line 2` → `Videos/2.*`, etc.):

```text
title:Date:month:year:Hours:Minutes
```

- `title` — Video title (colons inside the title are supported safely; parsed from the right).
- `Date` — Day of month (`1`–`31`).
- `month` — Month number (`1`–`12`) or short/full month name (`Dec`, `December`).
- `year` — 4-digit year (`2026`).
- `Hours` — 24-hour clock (`0`–`23`).
- `Minutes` — Minute (`0`–`59`, e.g. `00` or `30`).

## Setup & Run

```powershell
pip install -r requirements.txt
python uploader.py
```

1. Put numbered videos (`1.mp4`, `2.mp4`, ...) in `Videos/`.
2. Fill `title.txt` with one `title:Date:month:year:Hours:Minutes` line per video.
3. Run `python uploader.py`, pick **Schedule** or **Upload / Publish Now**, and choose your browser (`Brave`, `Chrome`, or `Edge`).
4. Sign into YouTube Studio once when the browser opens, stay on YouTube Studio, and press **Enter** in the terminal to start.

