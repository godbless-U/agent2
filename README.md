# Arnika NanoAgent Evo — v0.1.0

Local desktop agent, functional preview. Python 3.11–3.13 (recommended 3.12), Tkinter and SQLite FTS5. No hosted service or API key. No network requests by default. This is a **source distribution**, not a prebuilt Windows EXE. Model weights and third-party executables are not included. See [Persian setup and use](README_FA.md), [audit and limitations](docs/AUDIT_FA.md), and [test results](docs/TEST_REPORT.txt).

## Quick start

On Windows, install a trusted official Python distribution with Tcl/Tk and run `run-windows.bat`. Or run from the extracted directory:

```powershell
py -3 -m nanoagent
```

Linux: `python3 -m nanoagent` (Tkinter required). The GUI is designed for Windows, tested under Linux/Xvfb. For device stats and text PDF extraction, optionally install `requirements-optional.txt`; see the offline wheelhouse procedure in the Persian README.

No model: use `/help`, `/remember`, `/recall`, `/search`, `/inventory`, `/audit`, `/duplicates`, `/report`, `/create-skill`, `/plan`, `/approve`, `/run` and `/calc`.

Local model: use a trusted CPU-only llama.cpp build with `--device none` support and a local GGUF file. Configure both paths in the resource settings. No auto-download, remote API or model training. Test on a small model first. Model-driven plans must be reviewed/approved; the tool set is deliberately bounded.

## Test / build

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m nanoagent --self-test
```

GitHub Actions workflow `Windows build and tests` runs tests, builds a console-based PyInstaller onedir executable and tests the packaged worker. Upload all repository files, including `.github/`, to your repository; choose Actions → Windows build and tests → Run workflow. Download artifact only after the run succeeds. Keep the entire output folder, not just the EXE. The workflow has not been run in this environment. Local alternative: preinstall dependencies and PyInstaller, then run `build-windows.bat`.

## Design boundary

No arbitrary execution of imported scripts, no automatic remote tool execution, no full computer-control actions, no guarantee of arbitrary language understanding or full semantic review of every file. Source files are copied to a local workspace; deterministic operations create separate outputs. Windows resource limits target a worker Job Object, not all device activity. Linux has per-process address-space limits and lower process priority, not a strict percentage CPU cap. Storage quotas are application-level checks, not filesystem quotas. External executable paths must be trusted; Job Objects are not a security sandbox.
