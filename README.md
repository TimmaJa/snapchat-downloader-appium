# snapchat-downloader-appium

Save all your Snapchat Memories from an iPhone to a Mac, **with the original date and place**
in every file name and in the file's metadata.

Snapchat's own "Download My Data" export does not always work, and saving memories by hand
gives every file *today's* date. This tool drives the Snapchat app on your iPhone over USB
(like a very patient finger), saves memories one by one to the iPhone's camera roll, and
writes down the date and place of each one. Afterwards a second script renames the files
on the Mac:

```
2019-07-20_Gent_Snapchat_003.jpg
2021-02-11_Groningen_Snapchat_007.mp4
```

and puts the real date, time and city into the photo/video metadata, so Photos and other
apps sort them correctly.

Tested once, end to end, on ~1000 memories: iPhone 17 (iOS 26.1), Snapchat with a
**Dutch** interface, macOS with Xcode 27. See [Limitations](#limitations) before you start.

## How it works

| Part | Runs on | Does |
| --- | --- | --- |
| Xcode | Mac | Builds and signs a small helper app with your (free) Apple ID |
| WebDriverAgent | iPhone | Apple's UI-test runner: reads the screen and taps/swipes |
| Appium | Mac | Server that talks to WebDriverAgent over the USB cable |
| `snap_save.py` | Mac | Per memory: open ⋮, read date + place, export, tap Download, close, swipe to the next. Logs everything to `snap_log.csv` |
| `snap_rename.py` | Mac | Matches downloaded files to the log by save time, renames them and writes date/place metadata (exiftool) |

**Safety:** saving goes through Snapchat's "export or send" screen, which also lists your
friends. On that screen the script only ever taps the element named `camera_roll`
(Download) and the close arrow, and only after checking it is on that screen. It never
taps "Send", a friend or a story. If anything unexpected shows up, it stops, saves a
screenshot to `shots/` and tells you; it never guesses.

## What you need

- A Mac with ~15 GB free (Xcode is big) and Homebrew
- An iPhone with Snapchat, a USB cable, enough free space on the phone for your memories
- Any Apple ID (a free one is fine; it does not have to be the one on the phone)
- About 10 to 17 seconds per memory: roughly **200 to 300 memories per hour**. The phone can't be
  used while a batch runs. Batches of about an hour work well.

## One-time setup

### 1. Mac tools

```bash
brew install node exiftool
```

Install **Xcode** from the App Store, open it once, and let it install the iOS components.

### 2. Signing certificate (free Apple ID)

1. Xcode > Settings > Accounts > **+** > Apple ID. A "Personal Team" appears.
2. Select it > **Manage Certificates** > **+** > **Apple Development**.
3. Check in Terminal:
   ```bash
   security find-identity -v -p codesigning
   ```
   It should say `1 valid identities found`. If it says **0**, the Apple intermediate
   certificate is missing: download "Worldwide Developer Relations - G3" from
   <https://www.apple.com/certificateauthority/> and double-click it (login keychain).

### 3. Your settings

```bash
git clone <this repo> && cd snapchat-downloader-appium
./setup-mac.sh
```

This installs Appium and its iOS driver inside this folder and creates `my_settings.json`.
Fill it in:

- `team_id`: your Team ID. Find it with
  ```bash
  security find-certificate -c "Apple Development" -p | openssl x509 -noout -subject
  ```
  It is the 10 characters after `OU=`.
- `wda_bundle_id`: any unique id, e.g. `com.yourname.WebDriverAgentRunner`.

`my_settings.json` is in `.gitignore`; don't commit it.

### 4. iPhone

1. Plug the iPhone into the Mac (directly is safest) and unlock it. Tap **Trust** when
   asked. If it never asks: open Finder, click the iPhone in the sidebar, then Trust.
2. **Developer Mode**: Settings > Privacy & Security > Developer Mode > on. The phone restarts.
   (The switch only appears after the phone has been connected to a Mac with Xcode.)
3. Settings > Display & Brightness > Auto-Lock > **Never** (for the duration).
4. Turn on **Do Not Disturb**. A notification banner that gets tapped by accident opens
   another app; the script then stops.

### 5. First connection

Terminal window 1 (leave it open):

```bash
./start-appium.sh
```

Terminal window 2:

```bash
.venv/bin/python snap_save.py inspect first
```

The first time this builds the helper app on the phone, which takes a few minutes.

- macOS asks for your **login password** for `codesign`: enter it and click *Always Allow*.
- The iPhone refuses to open the helper app ("Untrusted Developer"): Settings > General >
  **VPN & Device Management** > your Apple ID > Trust. Then run the command again.
- "Could not find a pair record": unplug, plug in, Trust again (step 4.1).

With a free Apple ID the helper app works for **7 days**; after that it is rebuilt
automatically the next time you connect.

## Saving memories

Order is **oldest first**. In Snapchat open Memories, scroll down to the very oldest one and
open it (full screen).

Test first, without saving anything:

```bash
.venv/bin/python snap_save.py dry --max 5
```

It should print 5 lines with date and place. Then a real test:

```bash
.venv/bin/python -u snap_save.py run --max 10
```

Then do the [download and rename](#download-and-rename) step for these 10 and check the
result. If it looks right, run in batches:

```bash
.venv/bin/python -u snap_save.py run --max 250
```

You can stop any time (Ctrl+C or unplug). To continue later, open the last saved memory
(or one near it) and run the same command: the script finds its place in `snap_log.csv`
and continues after it. It refuses to start on a memory older than the last saved one.

What you will see in the output, all handled automatically:

- `viewer closed, reopening grid cell N`: Snapchat closes the viewer every ~30 memories.
- `found last saved memory (...)`: it found its place again.
- `skip_sound`: the memory has a licensed song that is no longer available, and Snapchat
  refuses to export it. It is logged with its date; save those few by hand later
  (open it > Edit > remove the song > save).
- `grid was in select mode, tapping Cancel`: a tap was taken as a long press.

If it stops, the message says why and where the screenshot is. Run again to resume.

## Download and rename

1. Open **Image Capture** on the Mac, select the iPhone, select everything saved since the
   batch started, and download to an **empty** folder, e.g. `~/Desktop/snap_import`.
2. Preview the matching:
   ```bash
   .venv/bin/python snap_rename.py ~/Desktop/snap_import --check
   ```
   Every file should match a log row. "No matching log row" means a file in that folder
   wasn't saved by this script.
3. Rename for real:
   ```bash
   .venv/bin/python snap_rename.py ~/Desktop/snap_import
   ```
   Output goes to `~/Desktop/snapchat_renamed` (next to the import folder), with a
   `rename_report.csv`. Running it again skips files it already did. Identical files are
   written once.
4. Empty the import folder and delete the batch from Photos on the iPhone to free space.

**Long videos** are saved by Snapchat as several ~10 second pieces. Each piece gets the
same date and place, with consecutive numbers (`_004`, `_005`, ...). Joining them back
together is not part of this tool (yet).

## When you are done

- Settings > Privacy & Security > Developer Mode > **off**
- Delete the **WebDriverAgentRunner** app from the iPhone
- Auto-Lock and Do Not Disturb back to normal
- Optional: delete Xcode to get the space back

## Limitations

- **Interface language.** The script finds buttons by their text in the **Dutch** Snapchat
  app (`Klaar`, `Annuleren`, ...). For another language, change the `TXT_...` lines at the
  top of `snap_save.py`. To see the texts on any screen: open it and run
  `.venv/bin/python poke.py NAME`, which prints every element and saves a screenshot to
  `inspect/`. Dates are parsed with `dateparser` and should work in most languages.
- Only tested on one iPhone model, one iOS version and one Snapchat version. Snapchat
  changes its app often; if a button moves or gets renamed, the script stops (it doesn't
  guess) and `poke.py` helps to find the new name.
- iPhone + Mac only. Not tested with My Eyes Only.
- The date and place are what Snapchat shows in the memory's ⋮ menu, to the minute.

## Disclaimer

Unofficial and not affiliated with Snap Inc. Automating the Snapchat app may be against
Snapchat's terms of service; use it only on your own account and at your own risk. Your
memories stay on your own devices: nothing is uploaded anywhere by this tool.
