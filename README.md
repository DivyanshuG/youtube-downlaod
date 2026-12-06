# Lumicrea for Mac

Download YouTube, Instagram and Pinterest videos, audio, subtitles and transcripts.
Convert video to MP3 or GIF. Works on Intel Macs and Apple Silicon Macs.

Only download videos you own or have permission to use.

## Get the app

1. Push this folder to a new GitHub repo.
2. Open the **Actions** tab, choose **Build Mac app**, press **Run workflow**.
3. Wait about 10 minutes. Two files appear at the bottom of the run:
   - `Lumicrea-Intel.zip` for Intel MacBooks (the older ones)
   - `Lumicrea-Apple-Silicon.zip` for M1, M2, M3 and newer

   Not sure which one? Apple menu, About This Mac. "Chip: Apple M…" means Apple Silicon. "Processor: Intel…" means Intel.
4. Unzip, drag **Lumicrea** to Applications.

To get a normal download page, push a tag like `v1.1.0`. The zips then attach to a GitHub Release.
The build also runs on the 1st of each month, so the app keeps a fresh yt-dlp (YouTube changes often).

## First time opening

The app is not signed with an Apple developer account, so macOS will complain.
Right-click the app, choose **Open**, then **Open** again.
If macOS says it is "damaged", run this once in Terminal:

    xattr -cr /Applications/Lumicrea.app

## What is inside

- `web/index.html` the screen
- `app.py` the window and the buttons
- `core.py` downloads (yt-dlp), MP3 and GIF (ffmpeg), settings
- FFmpeg is bundled, nothing to install
- Some YouTube links need Node. If the app shows a warning: `brew install node`

## Run it from source

    python3 -m pip install -r requirements.txt
    python3 app.py

Settings and history live in `~/Library/Application Support/VideoDesk`.
Downloads go to `~/Movies/Lumicrea` unless you choose another folder.

## Not included yet

- Connect AI page (shows "not included in this build")
- Apple signing and notarizing
