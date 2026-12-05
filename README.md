# TDS Macro

TDS Macro is a local desktop strategy editor and offline automation test application. Its original test range runs independently of Roblox. The runner reads rendered screenshots and clicks the owned test window through ordinary operating-system input.

## Launch

**Windows x64 portable build (Windows 11 target).** Download the tested package from the latest successful [Windows package verification run](https://github.com/TheGlubi/Tds-Macro/actions/workflows/windows-package.yml). Extract the complete `TDS-Macro` folder from the inner ZIP and double-click **Start TDS Macro.cmd**. Python, Tk and Pillow are bundled. For startup failures, run **Diagnose TDS Macro.cmd** from a terminal.

**From source.** Use Python 3.12 on Linux x86-64 with Tk and an X11 display, or Python 3.13 x64 with Tk on Windows.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes --only-binary=:all: -r requirements.txt
.venv/bin/python -m tdsmacro
```

On Windows, use `py -3.13 -m venv .venv`, then use `.venv\Scripts\python.exe` for the remaining commands.

## Run the offline range

1. Open **Dashboard**, choose **Offline range demonstration**, and select **Start offline**.
2. Keep **TDS Macro — Offline Range** in the foreground. The app reads the range's visible pixels. **History** shows confirmed results after the match.
3. Press **F7** in either application window to pause or resume, and **F8** to stop. The dashboard also has Pause / Resume and Stop controls. **Settings** changes the test scenario and repeat behavior.

**Strategies** edits versioned JSON, shows actions in order, and supports import, export, duplication, reordering, undo/redo and autosave. **Record clicks** records only interactions within the offline range and proposes semantic drafts from before/after visual evidence. **Calibration** imports or captures a local screenshot and stores marked points or regions as a draft. **History** opens retained evidence and exports diagnostics locally.

The bundled **Teehee v1 • Commander** profile is an editable source transcription. Its placement order, modifier names, abilities and actual game calibration need verification. Live input is disabled in the dispatcher and the package has no Roblox launch or input backend.

## Monitor a manually played TDS match

**Game Monitor** reads the focused Roblox client on Windows without sending input. It shows current HUD and tower readings, match confidence and capture status. Use the local batch collector to gather reference examples during one match. [Game Monitor setup and evidence instructions](docs/game-monitor.md)

## Verify and build

```bash
python3 -m unittest discover -s tests -v
PYTHONPATH=. python3 scripts/desktop-smoke.py --scenario normal
PYTHONPATH=. python3 scripts/ui-workflows.py
python3 scripts/build-windows.py
```

Run the desktop smoke test on a dedicated X11 display or a Windows desktop because it exercises the actual pointer. On Windows set `$env:PYTHONPATH = "."` in PowerShell before the smoke test. The release script checks the SHA-256 of both runtime artifacts and tests the output ZIP. It writes to `dist/TDS-Macro-win-x64.zip`.

Local data is stored in `%LOCALAPPDATA%\TDS Macro` on Windows and `$XDG_DATA_HOME/tds-macro` or `~/.local/share/tds-macro` on Linux. Use `--data-dir` for a test instance.

- [Implementation handoff](TDS_Macro_Codex_Implementation_Prompt_v1.md)
- [Architecture and dependencies](docs/architecture.md)
- [Profile format](docs/profiles.md)
- [Calibration and recording](docs/calibration.md)
- [Rules review](docs/rules-review.md)
- [Continuation acceptance matrix](docs/continuation.md)
- [Windows validation procedure](docs/windows-validation.md)
- [Baseline acceptance evidence](docs/acceptance.md)

- [Passive Windows TDS capture and missing evidence checklist](docs/tds-capture.md)
- [Passive Operator screenshot inspector and fixture checks](docs/operator-inspection.md)
