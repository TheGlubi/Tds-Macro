# Verify the extracted Windows x64 package

Use an interactive Windows 11 x64 desktop and extract the entire ZIP. The procedure uses the Python, Tk and Pillow inside the package. Verify the SHA-256 against the published checksum if the ZIP was transferred.

1. Launch **Start TDS Macro.cmd** from the extracted folder. Confirm Dashboard appears without requiring an installation. If it fails, run **Diagnose TDS Macro.cmd** from a terminal. Inspect `%LOCALAPPDATA%\TDS Macro\startup.log` or the fallback named in the error message. Retain the ZIP hash, OS build, display configuration and the log.
2. Start the demo and let the range keep focus. Confirm a native capture, an action sequence and a journal result. Press F7, confirm dispatch stops, then resume. Click a separate application while the range would dispatch and confirm zero new inputs. Use F8 from a separate window while the range is running and confirm a stop and a released left button.
3. From the extracted folder run `powershell -File .\scripts\windows-verify.ps1`. This uses the bundled interpreter and runs regression tests, native capture and pointer checks, focus loss, pause/resume, independent F8 with Tk handlers disabled, recorder/editor checks, and two hours of native offline endurance. Keep the computer unlocked and reserve the pointer and display while the scripts run. The verifier saves both stdout and stderr, including a Python traceback, and returns the failing Python exit status. Results default to `%LOCALAPPDATA%\TDS Macro\verification`.
4. Repeat the desktop checks with Windows Display scaling at 100% and 125% using `-SkipEndurance` for the second scale and a different `-ReportDirectory`. Record the real setting and DPI. Moving between different-DPI displays, fullscreen, and screen occlusion should withhold input if geometry or landmarks become unverified. Record the result rather than assuming support.

Windows execution needs a Windows machine. Building and inspecting the ZIP on Linux does not verify the Win32 API, window focus, DPI, or pointer behavior on Windows.

The native endurance report checks worker liveness, screenshot freshness, screen and match progress, and a heartbeat from Tk independently of the Tk process. On Windows it records working-set KiB and process handle count when available. An unavailable resource measurement is labeled explicitly.
