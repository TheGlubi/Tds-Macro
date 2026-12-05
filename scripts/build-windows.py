"""Assemble a portable Windows x64 ZIP on Linux or Windows with Python 3.12+."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PYTHON = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20250918/"
    "cpython-3.13.7%2B20250918-x86_64-pc-windows-msvc-install_only.tar.gz",
    "005cb2abf4cfa4aaa48fb10ce4e33fe4335ea4d1f55202dbe4e20c852e45e0f9",
)
PILLOW = (
    "https://files.pythonhosted.org/packages/d7/ed/1b16fb66a37e1b9e41370b93b2c614c7da761a5b2a41dc333f7af4639962/"
    "pillow-13.0.0-cp313-cp313-win_amd64.whl",
    "9dda0788a9932776a75d8bcc020076edc308ce2508b51f6739a45e3158b3fc42",
)
VISION = {
    "numpy": (
        "https://files.pythonhosted.org/packages/57/fb/48649b4971cde70d817cf97a2a2fdc0b4d8308569f1dd2f2611959d2e0cf/numpy-2.4.4-cp313-cp313-win_amd64.whl",
        "5c70f1cc1c4efbe316a572e2d8b9b9cc44e89b95f79ca3331553fbb63716e2bf",
    ),
    "opencv": (
        "https://files.pythonhosted.org/packages/4a/90/b338326131ccb2aaa3c2c85d00f41822c0050139a4bfe723cfd95455bd2d/opencv_python_headless-4.13.0.92-cp37-abi3-win_amd64.whl",
        "77a82fe35ddcec0f62c15f2ba8a12ecc2ed4207c17b0902c7a3151ae29f37fb6",
    ),
}


def verified(path, artifact, cache):
    url, digest = artifact
    if cache and cache.exists():
        shutil.copyfile(cache, path)
    else:
        with urlopen(url, timeout=60) as response, path.open("wb") as target:
            shutil.copyfileobj(response, target)
    with path.open("rb") as file:
        actual = hashlib.file_digest(file, "sha256").hexdigest()
    if actual != digest:
        raise ValueError(f"Unexpected SHA-256 for {url}: {actual}")


def package(output, runtime, wheel):
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="tds-macro-build-") as temp:
        work = Path(temp)
        archive, pillow = work/"runtime.tar.gz", work/"pillow.whl"
        verified(archive, PYTHON, runtime)
        verified(pillow, PILLOW, wheel)
        bundle = work/"TDS-Macro"
        bundle.mkdir()
        with tarfile.open(archive) as source:
            source.extractall(bundle, filter="data")
        for debug_symbols in (bundle/"python").rglob("*.pdb"):
            debug_symbols.unlink()
        library = bundle/"python"/"Lib"/"site-packages"
        library.mkdir(exist_ok=True)
        with ZipFile(pillow) as source:
            source.extractall(library)
        for name, artifact in VISION.items():
            dependency = work / f"{name}.whl"
            verified(dependency, artifact, None)
            with ZipFile(dependency) as source:
                source.extractall(library)
        # Keep the runtime's own and wheel's third-party notices with the bundle.
        shutil.copytree(ROOT/"tdsmacro", bundle/"tdsmacro", ignore=shutil.ignore_patterns("__pycache__"))
        for folder in ("docs", "scripts", "tests"):
            shutil.copytree(ROOT/folder, bundle/folder, ignore=shutil.ignore_patterns("__pycache__"))
        for file in ("README.md", "requirements.txt", "TDS_Macro_Codex_Implementation_Prompt_v1.md"):
            shutil.copyfile(ROOT/file, bundle/file)
        launcher = '@echo off\r\ncd /d "%~dp0"\r\nstart "" "%~dp0python\\pythonw.exe" -m tdsmacro\r\n'
        (bundle/"Start TDS Macro.cmd").write_bytes(launcher.encode("ascii"))
        diagnostic = (
            '@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\n'
            '"%~dp0python\\python.exe" -m tdsmacro %*\r\n'
            'if errorlevel 1 pause\r\n'
        )
        (bundle/"Diagnose TDS Macro.cmd").write_bytes(diagnostic.encode("ascii"))
        if not (bundle/"python"/"DLLs"/"_tkinter.pyd").exists():
            raise ValueError("Windows runtime does not include Tk.")
        name = shutil.make_archive(str(output.with_suffix("")), "zip", work, bundle.name)
        with ZipFile(name) as built:
            if built.testzip():
                raise ValueError("Output ZIP integrity check failed.")
        return Path(name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"dist"/"TDS-Macro-win-x64.zip")
    parser.add_argument("--runtime-cache", type=Path)
    parser.add_argument("--wheel-cache", type=Path)
    args = parser.parse_args()
    print(package(args.output.resolve(), args.runtime_cache, args.wheel_cache))
