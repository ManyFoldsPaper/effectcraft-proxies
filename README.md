# EffectCraft Proxies

[![CI](https://github.com/ManyFoldsPaper/effectcraft-proxies/actions/workflows/ci.yml/badge.svg)](https://github.com/ManyFoldsPaper/effectcraft-proxies/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**One click makes every clip in an EffectCraft project preview smoothly.**

Select your `.ecproj`, pick a size, click once. The app encodes small H.264
proxies for every clip in the project, links them, and enables them — so the
timeline plays instead of sitting on “Caching frames”.

![EffectCraft Proxies](docs/screenshot.png)

## The problem

EffectCraft composites on the CPU when the GPU can't be used (older Intel
graphics, virtual machines, remote desktops). Decoding 1080p H.264 on a CPU can
take 300–400 ms **per frame**, no matter what preview resolution you choose.
Changing preview quality, RAM cache size or zoom settings doesn't help, because
the cost is in decoding the original file.

Replace the decode source with a 480-pixel-wide proxy and the same frame takes
~90 ms. On an i5-4200U laptop:

| Clip used | Frame render |
| --- | --- |
| Original 1080p | ~400 ms |
| 480 px proxy | ~90 ms |

## What it does

- Finds every video clip in the project (including clips inside nested comps).
- Encodes a proxy next to your other preview media — never on the source card.
- Writes the proxy path and **enables** it, in the same format EffectCraft uses.
- Keeps a timestamped backup of the project next to it.
- Reuses proxies that already exist and match the chosen size.
- Turns proxies off again — optionally deleting the files — when the edit is
  finished, so you go back to full-resolution footage.
- Leaves your original footage completely untouched.

It edits the project file directly, so **no EffectCraft CLI is required** — only
the app and ffmpeg.

## Install

### Download a binary

Grab the build for your OS from the [Releases page](https://github.com/ManyFoldsPaper/effectcraft-proxies/releases).
The binaries bundle ffmpeg, so nothing else is needed.

| OS | File |
| --- | --- |
| Windows | `effectcraft-proxies-windows.exe` |
| macOS | `effectcraft-proxies-macos` |
| Linux | `effectcraft-proxies-linux` |

On macOS, right-click → **Open** the first time (unsigned build). On Linux,
`chmod +x effectcraft-proxies-linux`.

### From source

```bash
git clone https://github.com/ManyFoldsPaper/effectcraft-proxies.git
cd effectcraft-proxies
python -m pip install .
effectcraft-proxies
```

Needs Python 3.10+ and [ffmpeg](https://ffmpeg.org/download.html) on your `PATH`:

```bash
# Windows
winget install Gyan.FFmpeg
# macOS
brew install ffmpeg
# Debian/Ubuntu
sudo apt install ffmpeg
# Arch
sudo pacman -S ffmpeg
```

No ffmpeg? `pip install ".[ffmpeg]"` installs a bundled static build.

## Use

1. Close EffectCraft (the project file must not be open, or a later save could
   overwrite the proxy links).
2. Open **EffectCraft Proxies**.
3. Pick your `.ecproj` — or drag it onto the window.
4. Choose **480** for the fastest previews (or 640/960 for sharper ones).
5. Click **Make proxies & enable**.
6. Open the project and press Space.

Do it once per project. Re-running is cheap: existing proxies are reused.

## When the edit is finished

You can undo the proxies from the same window:

**Remove proxies…** gives you three choices:

| Option | What it does |
| --- | --- |
| **Turn off (keep files)** | Switches every proxy off. The project links stay, so re-enabling is instant if you keep editing. |
| **Turn off + delete files** | Also deletes the proxy files (and the project's proxy folder if it ends up empty), freeing the space. |
| **Remove links entirely** | Deletes the files *and* removes the proxy entries, returning the project to a clean, un-proxied state. |

Your original footage is never touched in any of these. A backup of the project
is still written first, and re-running **Make proxies & enable** rebuilds
everything from scratch.

## Before you export

Proxies are for playback. When you render the final video, turn them off:

**Render Settings → Proxy Use → Use No Proxies**

Otherwise the export is limited to the proxy resolution.

## Where proxies live

By default:

| OS | Folder |
| --- | --- |
| Linux / Windows | `~/Videos/effectcraft-proxies/<project-name>/` |
| macOS | `~/Movies/effectcraft-proxies/<project-name>/` |

Override with `--proxy-dir` on the command line or the `EFFECTCRAFT_PROXY_DIR`
environment variable. The project stores **absolute** proxy paths, so if you move
the project to another computer (or another user account), simply run the app
again there — it re-encodes and re-links locally.

## Command line

Useful for scripting or for checking a whole folder:

```bash
# make proxies
effectcraft-proxies --cli "my edit.ecproj" --width 480

# turn them off, keeping the files
effectcraft-proxies "my edit.ecproj" --remove

# turn off, delete the proxy files, and unlink them
effectcraft-proxies "my edit.ecproj" --remove --detach --delete-files
```

Options: `--width {480,640,960}`, `--proxy-dir DIR`, `--remove`,
`--delete-files`, `--detach`.

## Safety

- A backup is written next to the project:
  `<project>.ecproj.bak-YYYYMMDD-HHMMSS`. Repeated runs in the same second get
  a `-2`, `-3` suffix, so an earlier backup is never overwritten.
- Originals are opened read-only and never renamed or replaced.
- Proxy files are only deleted when they live inside the app's own proxy folder
  **and** their name ends in `.proxy.mov`/`.proxy.mp4`. Nothing else is touched.
- The app warns if EffectCraft appears to be running.
- Only the `proxy` field of footage items is added/changed.


## Limitations

- Video clips only; stills, solids and audio-only items are skipped.
- It does not change your work area or trim the timeline.
- The `.ecproj` format is not officially documented. The app follows schema 2
  (EffectCraft 0.25.x) and is designed to fail loudly rather than corrupt a
  project — but keep the backup until you've confirmed the project opens.
- Effects are rendered at proxy resolution in preview, as expected.

## Development

```bash
git clone https://github.com/ManyFoldsPaper/effectcraft-proxies.git
cd effectcraft-proxies
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

Layout:

```
src/effectcraft_proxies/
  core.py           project parsing, encoding, proxy writing (no Qt)
  gui.py            PyQt6 window
  platform_utils.py process detection, opening folders
  __main__.py       CLI entry point
tests/              unit tests (no GUI, no ffmpeg needed)
```

Build a single-file binary locally:

```bash
pip install pyinstaller imageio-ffmpeg
pyinstaller --noconfirm --onefile --windowed --name effectcraft-proxies \
  --collect-all imageio_ffmpeg run.py
```

## License

MIT. See [LICENSE](LICENSE).

Not affiliated with, endorsed by, or sponsored by the makers of EffectCraft.
“EffectCraft” is used only to describe compatibility.
