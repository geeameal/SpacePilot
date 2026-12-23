# SpacePilot

A lightweight Windows utility for storage monitoring, review-first disk cleanup and finding large files. Built for people who regularly handle large projects, datasets, and development tools.

**v0.4.0 — development preview**, not yet a production-ready cleaner. Always review what is selected, back up important files and test the app with nonessential data first.

## Get started

The source ZIP contains no prebuilt executable. To test immediately, extract it and double-click `Run_SpacePilot.bat` if Python is installed. Alternatively, double-click `Build_Windows_EXE.bat` to build the executable on a Windows PC with enough available disk space.

### Windows executable
Open the repository's [Actions](https://github.com/geeameal/SpacePilot/actions) tab, select a successful Windows build, and download its `SpacePilot-Windows` artifact. Extract it and launch `SpacePilot.exe`. An unsigned preview may trigger a Windows reputation warning. Verify the source/build and do not bypass warnings if unsure.

### Run source
On Windows 10/11, install Python 3.11 or newer with Tkinter (included in the standard Windows installer). In the extracted source directory:
```bat
py -3 spacepilot.py
```
Source execution requires the signing-verification dependency: `py -3 -m pip install -r requirements.txt`. The packaged executable includes it. Do not run as Administrator.

## How it works
- **Disk dashboard:** fixed internal drives, capacity, free space and low-space status.
- **Cleanup:** scan, review estimated file counts/bytes and exact file paths, choose categories, explicitly confirm permanent deletion. A fresh scan is required after each cleanup.
- **Allowed cleanup:** top-level `.tmp` and `.temp` files in Local AppData Temp, older than 14 days; pip HTTP caches older than 7 days and wheel caches older than 30 days. Last-write and last-access age are checked. Cache downloads may need to be fetched again.
- **Large files:** pick a folder for a read-only report of up to 50 files at least 100 MiB. Double-click to open the containing directory. This scan may take a while.
- **Smart archive:** scan a personal folder or drive with adjustable age (30–365 days) and minimum size (10–1024 MiB). Recommendations use the most recent of recorded access, modification and available creation timestamps. See the largest 250 matches, their paths, dates and estimated logical bytes. Cancel a long scan, export displayed candidates as CSV, or select an external destination to check capacity. This is a read-only, on-demand recommendation engine: it never transfers or deletes files. Windows can disable or delay access-time updates, so old timestamps are not proof of inactivity. Copy projects as complete units with related files, verify them, and decide manually whether to remove originals. Do not treat different drive letters as proof of separate physical drives.
- **Monitoring:** optional Windows scheduled task every two hours, while signed in; alerts below 15% free, at most once per day. No background resident scan or scheduled deletion. Disable monitoring before relocating or deleting the application.
- **History:** local rotating log under Local AppData/SpacePilot.
- **Progress:** the operation bar animates during discovery and displays live scanned/matching file counts. Cleanup and update downloads show measurable progress when a total is known.
- **Updates:** publisher-signed release checks at launch and daily, and optional user-confirmed side-by-side installation (after the publisher configures a pinned signing key). A verified, newer release can specify a minimum supported version. An unavailable, unsigned or invalid service cannot lock the app. See [Update guidance](docs/UPDATES.md).

## Archive workflow — folder-first
1. Select **Smart archive**, choose a personal source folder or drive, set age and minimum size.
2. Leave **Group whole folders** enabled and scan. Each immediate child directory is one nonoverlapping group, including observed sizes of all its regular files recursively, regardless of individual size or extension. Loose files in the source root are separate; the scan root itself is never recommended.
3. Review the full folder, old matching bytes, newest recorded activity and number of recently active files. Recognized older data is combined to meet the size threshold; even many small files can qualify. Excluded/unreadable paths, hardlinks and software indicators prevent whole-folder archive/delete recommendations. Docker application directories and ISO images are excluded from individual archive recommendations.
4. Mixed folders can be explored with **Scan inside**; **Up one folder** returns to the parent. Select a result and set a review decision (Keep, Archive, or Review for deletion). Mixed, software-like, incomplete or cancelled results can only be marked Review or Keep.
5. **Reveal in Explorer** selects the whole folder in its parent, so you can copy the entire folder or inspect it before moving or deleting. Loose GIS components open their containing directory. The decision is not an executed action. Choose an actual separate external drive, copy the entire project, verify it opens, and only then consider removing the original. For deletion, independently establish that the folder is obsolete or backed up; timestamp age alone is not sufficient.
6. Export CSV to preserve the visible results and the decisions. Only up to 250 displayed groups are exported; aggregate summary covers all matching groups. Folder sizes with exclusions are observed, not exact full sizes. Uncheck grouping to inspect individual files.

The scan excludes recognized system, hidden, cloud-sync, temporary, application and development-environment folders, and does not follow links/reparse points. Software detection is conservative and not exhaustive. Windows may disable/delay last-access recording. SpacePilot cannot know whether another application uses a specific file. Group inspection and recommendations are read-only; no automatic transfer or deletion is performed.

## Safety boundaries
No recursive removal of Temp, Downloads, Documents, GIS data, project folders, personal files, registry, Windows Update files, system folders or restore points. Only the four fixed allowlisted categories may be cleaned. Symlinks, reparse points and hardlinked files are skipped; the preview is compared with the current file just before deletion. Access denied and changed files are skipped. As with any path-based cleaner, do not run concurrently with software that is actively manipulating these cache locations. There is no undo. Space estimates are logical file bytes, not a guarantee of physical capacity recovered.

The app runs in the current user's context and requires no admin access; Windows can restrict scheduling or access to some folders. Monitoring is off until enabled. The app transmits no file lists or history; the update checker makes an optional request to GitHub.

For deeper OS-managed cleanup, the app links to Windows storage settings rather than modifying protected system files itself.

## Development
```bat
py -3 -m pip install -r requirements.txt pyinstaller==6.11.1
py -3 -m unittest discover -s tests -v
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name SpacePilot spacepilot.py
```
The executable is built in `dist/SpacePilot.exe`. GitHub Actions builds it on Windows and uploads it as an artifact.

## Roadmap
- Windows live-machine testing and signed releases.
- Optional weekly archive recommendations and verified copy workflow.
- More narrowly validated cache categories and safe Windows-native cleanup integration.
- User-configurable opt-in automatic cleanup after safety testing.
- Duplicate finder (read-only first), CPU/RAM monitoring, startup diagnostics.
- Activate the publisher signing key and test the signed upgrade bridge on actual Windows installations.

MIT license; community feedback is welcome.
