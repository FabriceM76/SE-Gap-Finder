# SE Gap Finder 1.4 – Subtitle Edit 5.4 plugin (Windows and Mac)

**Author:** Fabrice B. MOUVEAU · © 2026 · Free and open source under the MIT License (see `LICENSE.txt`).

Finds speech in the video that **no cue covers** and puts a **bookmark next to the number of
every cue you need to fix**, right inside Subtitle Edit. Each bookmark has a note that tells you what's wrong.
It also opens the visual HTML report.

## Languages
Works for subtitles in **any language**. Detection uses only the audio (loudness + a voice detector) and the cue
times, never the text. Version 1.1 was tested with subtitles in Spanish, English, French, German, Italian, Portuguese, Hebrew,
Dutch, Russian, Greek, Turkish, Polish, Norwegian, Swedish, Danish, Japanese, Chinese and Korean:
- identical results whatever the subtitle language;
- the report shows each script correctly: Hebrew right to left, Japanese / Chinese / Korean with their own glyphs,
  long lines shortened to fit their cue;
- the drag-and-drop batch tool also reads older files saved in a legacy encoding (Windows Cyrillic, Greek, Hebrew,
  Turkish, Central European, Western European, Shift-JIS, GBK/GB18030, Big5, Korean).
The voice detector (Silero) is trained on speech in many languages; recorded speech was tested in French
and English. A quick check with one hand-corrected file per language is still recommended before roll-out.
Bookmark notes and the report itself are in English for every language.

## Install on Windows (once)

1. **Python 3** must be installed (python.org, tick *"Add python.exe to PATH"*).
   You already have it if the drag-and-drop version of the tool worked.
2. In Subtitle Edit: **Options › Settings › Appearance › Show Plugins menu** (turn it on).
3. **Plugins › Manage plugins…** and open the plugins folder (in the portable zip version it's
   the `Plugins` folder next to `SubtitleEdit.exe`).
4. Copy **both** folders from this zip into it, keeping their names:
   - `SE Gap Finder`
   - `SE Gap Finder - Remove bookmarks`
5. In the `SE Gap Finder` folder, double-click **INSTALL.bat** (installs `numpy` and `onnxruntime`).
   Mac users: see the next section instead.
6. Restart Subtitle Edit if the two entries don't show up in the **Plugins** menu.

## Install on a Mac (once)

The same zip works on Mac: Subtitle Edit picks the Mac launcher by itself.

1. **Python 3**: install it from [python.org/downloads/macos](https://www.python.org/downloads/macos/)
   (the *macOS 64-bit universal2 installer*), unless you already have it.
2. In Subtitle Edit: **Options › Settings › Appearance › Show Plugins menu** (turn it on).
3. **Plugins › Manage plugins…** › **Open containing folder**. Finder opens Subtitle Edit's plugins folder
   (it is hidden: `~/.config/Subtitle Edit/Plugins`, so always open it this way).
4. Double-click the zip to unpack it, then drag **both** folders into that Finder window, keeping their names:
   - `SE Gap Finder`
   - `SE Gap Finder - Remove bookmarks`
5. Run the setup **from Terminal** (Applications › Utilities › Terminal): type `bash ` (with a space),
   drag **INSTALL.command** from the `SE Gap Finder` folder into the Terminal window, and press Return.
   It installs `numpy` and `onnxruntime`, and unblocks the plugin files. Why Terminal: macOS refuses to
   double-click scripts downloaded from the internet that are not signed by a registered developer;
   started this way, it is allowed.
6. Restart Subtitle Edit. The **Plugins** menu now lists *Find uncovered speech (gaps)* and
   *Remove gap bookmarks*.

On a Mac the report opens in your default browser, and the progress window appears while the audio is checked.
If something goes wrong, the message in Subtitle Edit says what to do; details are in `launcher.log` in the
`SE Gap Finder` folder.

## Use

1. Open your `.vtt` **and the video** (the plugin analyses the video's audio, using Subtitle Edit's own ffmpeg).
2. **Plugins › Find uncovered speech (gaps)**, or its shortcut (**Ctrl+Alt+G** on Windows; on a Mac, the one shown next to the menu entry).
   A small "Checking … for speech not covered by any cue" window appears for a few seconds.
3. Every cue to fix now has a **gold bookmark icon next to its number**.
   Select it to see the note under the text box, for example
   *[GAP] End too early: speech continues 0.31s after this cue (until 00:03:51,707). Extend the end.*
   The report (`name.gaps.html`, saved next to your subtitle) opens with the same cue numbers in gold.
4. Fix the timings, then run the plugin again. It replaces its old bookmarks with new ones, so only
   the problems still left are marked. **Ctrl+Z** undoes a run.
5. When you've finished: **Plugins › Remove gap bookmarks**. Your own bookmarks are kept.

Tips:
- If Subtitle Edit asks *"apply to selected lines or all lines?"*, choose **all lines**
  (tick *Do not ask again*). If you choose selected lines, only problems touching those lines are marked.
- To jump from bookmark to bookmark, assign a key to **Go to next bookmark** in Options › Shortcuts.
- The plugin only sets bookmarks: it never changes text or timings. Your file stays exactly as it was
  until you save your own fixes.

What it reports, and which cue gets bookmarked:

| Finding (report colour) | Meaning | Bookmarked, note starts with |
|---|---|---|
| **Missing lines** (red) | 1 s or more of speech with no subtitle in one gap between two cues, even when it touches a cue or is split by short pauses | Both cues around it: `[GAP] !! MISSING LINE !! 2.4s of speech with no subtitle…` |
| End too early (orange) | Short stretch: the cue ends too early | That cue: `[GAP] END TOO EARLY: …` |
| Start too late (yellow) | Short stretch: the cue starts too late | That cue: `[GAP] START TOO LATE: …` |
| In between (blue) | Short stretch filling the gap between two cues | Both cues: `[GAP] IN BETWEEN: …` |
| No cue nearby (purple) | Short stretch with no cue next to it | Both neighbours: `[GAP] NO CUE NEARBY: …` |
| Cue over silence (teal) | A cue sitting over silence (probably shifted) | That cue: `[GAP] OVER SILENCE: …` |
| Probably a breath (grey) | Sound with no voiced part: a breath or a sigh | **Not bookmarked**: listed at the end of the report only |

When a cue has several notes, the missing-line note always comes first.

In the report, **Cues to check** is grouped by finding, in that order (breaths last, not bookmarked), and missing lines
are framed in red. Click a type (in *Cues to check* or in the totals at the top) to show only that type in the
whole-file strip and the cards; click it again, or *show all*, to see everything.

### Bookmark colours in Subtitle Edit
- **Subtitle Edit 5.3 / 5.4** has only one bookmark colour, so every bookmark looks the same. Use the
  note under the text box instead: `!! MISSING LINE !!` is the one to fix first.
- **The next Subtitle Edit version** has three bookmark colours (Options › Settings › Appearance:
  *Bookmark color*, *color 2*, *color 3*) and also shows bookmarks on the waveform. SE Gap Finder uses:
  - colour 1 for your own bookmarks (left untouched),
  - colour 2 for timing problems (end too early, start too late, in between, no cue nearby, over silence),
  - colour 3 for **missing lines**: set *Bookmark color 3* to red.
  
  The drag-and-drop tool already writes these colours into the `.SE.bookmarks` file. The plugin menu sends them
  too, and they appear as soon as Subtitle Edit accepts bookmark colours from plugins.

Breaths are recognised because they have no vocal-cord vibration (pitch). Voiced sighs (*hmm*, *ah*) and
very short unvoiced word endings may still be reported either way.

## Settings
After the first run, the file `options.json` is created in Subtitle Edit's
`Plugins\Data\Find uncovered speech (gaps)` folder:

```json
{ "min_gap": 0.10, "threshold": 0.30, "vad": "auto", "open_report": true, "write_csv": false,
  "missing_min": 1.0, "breath_check": true }
```
- `min_gap`: smallest uncovered speech to report, in seconds (0.05 = even tinier gaps)
- `threshold`: lower = more sensitive to soft speech
- `open_report`: `false` = don't open the HTML report automatically
- `write_csv`: `true` = also write `name.gaps.csv`
- `missing_min`: this much uncovered speech in one gap (seconds) is reported as one *missing line*
- `breath_check`: `false` = report breaths and sighs as uncovered speech like any other sound

Settings added by a newer version are written into an existing `options.json` automatically.

## If something goes wrong
Subtitle Edit shows the plugin's message. For more detail, look at `launcher.log` in the `SE Gap Finder`
folder and `last_run.log` in `Plugins\Data\Find uncovered speech (gaps)`.

## Without Subtitle Edit (batch mode)
The `SE Gap Finder` folder still contains the drag-and-drop tools:
drop a `.vtt` + video (or a whole folder) onto **Find gaps - drop files here.bat**.
This writes the report and a `.SE.bookmarks` file that Subtitle Edit loads when it opens the subtitle.
Mac: the `.bat` files are Windows only. In Terminal, run
`python3 "<path to>/SE Gap Finder/se_gap_finder.py" video.mp4 subtitles.vtt` (or give a folder) instead.

---
`SeGapFinder.exe` (Windows) and `SeGapFinder.sh` (Mac) are small launchers that start `se_gap_finder.py` with your Python.
The Windows launcher's source is in `source/launcher.c`. The voice detector is Silero VAD (MIT licence, see SILERO_VAD_LICENSE.txt).

## Author and licence
SE Gap Finder was created by **Fabrice B. MOUVEAU**, professional French/English transcriber and subtitler.

Copyright © 2026 Fabrice B. MOUVEAU. Released under the MIT License: you may use, copy, change and share
it, including for commercial work, as long as the copyright notice and `LICENSE.txt` stay with every copy.
Silero VAD (`silero_vad.onnx`) is © Silero Team, MIT License.
