"""Build dist/Chromix-Setup.exe, which installs Chromix with its own Python.

Run on Windows with uv and Inno Setup 6:

    uv run --no-project python packaging/windows/build.py

Other systems can only assemble the folder in build/windows, for a look at its contents.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / "build" / "windows"
APP = WORK / "Chromix"
PYTHON = "3.12"


def run(*command: object) -> None:
    subprocess.run([str(part) for part in command], cwd=ROOT, check=True)


def assemble() -> None:
    """Put Python, the locked packages and Chromix in one folder."""
    if WORK.exists():
        shutil.rmtree(WORK)
    APP.mkdir(parents=True)
    pythons = WORK / "pythons"
    run("uv", "python", "install", "--no-bin", "--install-dir", pythons, f"cpython-{PYTHON}-windows-x86_64-none")
    # uv may add a link named after the minor version, so match the full version only.
    [python] = pythons.glob(f"cpython-{PYTHON}.*-windows-*")
    # On other systems uv adds a link that points nowhere.
    shutil.copytree(python, APP / "python", ignore_dangling_symlinks=True)

    requirements = WORK / "requirements.txt"
    run("uv", "export", "--quiet", "--locked", "--no-dev", "--no-emit-project", "--output-file", requirements)
    run("uv", "build", "--quiet", "--wheel", "--out-dir", WORK)
    [wheel] = WORK.glob("chromix-*.whl")
    install = (
        "uv", "pip", "install", "--quiet", "--target", APP / "python" / "Lib" / "site-packages",
        "--python-platform", "x86_64-pc-windows-msvc", "--python-version", PYTHON, "--only-binary", ":all:",
    )
    run(*install, "--require-hashes", "--requirements", requirements)
    run(*install, "--no-deps", wheel)
    for name in ("Chromix.cmd", "chromix.ico"):
        shutil.copy(HERE / name, APP / name)


def pack() -> None:
    """Compile once here so that the first start is not slow, then make the installer."""
    run(APP / "python" / "python.exe", "-I", "-m", "compileall", "-q", "-j", "0",
        "--invalidation-mode", "unchecked-hash", APP / "python" / "Lib")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    compiler = shutil.which("ISCC") or Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6" / "ISCC.exe"
    run(compiler, "/Qp", f"/DVersion={version}", f"/DSource={APP}", f"/DOutput={ROOT / 'dist'}", HERE / "chromix.iss")


if __name__ == "__main__":
    assemble()
    if os.name == "nt":
        pack()
        print("Built", ROOT / "dist" / "Chromix-Setup.exe")
    else:
        print("Assembled", APP, "- making the installer needs Windows")
