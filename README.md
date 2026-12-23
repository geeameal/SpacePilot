# SpacePilot

A lightweight Windows utility for storage monitoring, review-first disk cleanup and finding large files. Built for people who regularly handle large projects, datasets, and development tools.

**v0.1.0 — development preview**, not yet a production-ready cleaner. Always review what is selected, back up important files and test the app with nonessential data first.

## Get started

The source ZIP contains no prebuilt executable. To test immediately, extract it and double-click `Run_SpacePilot.bat` if Python is installed. Alternatively, double-click `Build_Windows_EXE.bat` to build the executable on a Windows PC with enough available disk space.

### Windows executable
Open the repository's [Actions](https://github.com/geeameal/SpacePilot/actions) tab, select a successful Windows build, and download its `SpacePilot-Windows` artifact. Extract it and launch `SpacePilot.exe`. An unsigned preview may trigger a Windows reputation warning. Verify the source/build and do not bypass warnings if unsure.

### Run source
On Windows 10/11, install Python 3.11 or newer with Tkinter (included in the standard Windows installer). In the extracted source directory:
```bat
py -3 spacepilot.py
```
No Python packages are needed at runtime. Do not run as Administrator.

## How it works
- **Disk dashboard:** fixed internal drives, capacity, free space and low-space status.
- **Cleanup:** scan, review estimated file counts/bytes and exact file paths, choose categories, explicitly confirm permanent deletion. A fresh scan is required after each cleanup.
- **Allowed cleanup:** top-level `.tmp` and `.temp` files in Local AppData Temp, older than 14 days; pip HTTP caches older than 7 days and wheel caches older than 30 days. Last-write and last-access age are checked. Cache downloads may need to be fetched again.
- **Large files:** pick a folder for a read-only report of up to 50 files at least 100 MiB. Double-click to open the containing directory. This scan may take a while.
- **Monitoring:** optional Windows scheduled task every two hours, while signed in; alerts below 15% free, at most once per day. No background resident scan or scheduled deletion. Disable monitoring before relocating or deleting the application.
- **History:** local rotating log under Local AppData/SpacePilot.
- **Updates:** manually check the project's official GitHub release metadata and open the release page. No silent downloading or execution.

## Safety boundaries
No recursive removal of Temp, Downloads, Documents, GIS data, project folders, personal files, registry, Windows Update files, system folders or restore points. Only the four fixed allowlisted categories may be cleaned. Symlinks, reparse points and hardlinked files are skipped; the preview is compared with the current file just before deletion. Access denied and changed files are skipped. As with any path-based cleaner, do not run concurrently with software that is actively manipulating these cache locations. There is no undo. Space estimates are logical file bytes, not a guarantee of physical capacity recovered.

The app runs in the current user's context and requires no admin access; Windows can restrict scheduling or access to some folders. Monitoring is off until enabled. The app transmits no file lists or history; the update checker makes an optional request to GitHub.

For deeper OS-managed cleanup, the app links to Windows storage settings rather than modifying protected system files itself.

## Development
```bat
py -3 -m unittest discover -s tests -v
py -3 -m pip install pyinstaller
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name SpacePilot spacepilot.py
```
The executable is built in `dist/SpacePilot.exe`. GitHub Actions builds it on Windows and uploads it as an artifact.

## Roadmap
- Windows live-machine testing and signed releases.
- More narrowly validated cache categories and safe Windows-native cleanup integration.
- User-configurable opt-in automatic cleanup after safety testing.
- Duplicate finder (read-only first), CPU/RAM monitoring, startup diagnostics.
- Verified release checksums and optional guided upgrade flow.

MIT license; community feedback is welcome.
