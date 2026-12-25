"""Build KiSim's compiled code for this computer, into kisim/compiled/.

    python native/build.py

Needs git, a C compiler (cc, or the one CC names) and, the first time, the internet: it fetches
simavr, the AVR simulator, at a fixed commit into native/build/. simavr is GPL-3.0, as KiSim is.
"""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from kisim import native

SIMAVR = "https://github.com/buserror/simavr.git"
COMMIT = "56ceb63de7a9529f24eddd3f5114c6a38fb3a1ae"
WORK = HERE / "build"
CORES = ("mega328", "megax8", "tiny85", "tinyx5", "mega2560")
LEFT_OUT = ("run_avr.c",)
FLAGS = ["-O2", "-std=gnu99", "-fPIC", "-fvisibility=hidden"]


def fetch() -> Path:
    """simavr's source, with KiSim's patches."""
    source = WORK / "simavr"
    patches = sorted((HERE / "patches").glob("*.patch"))
    done = WORK / "fetched"
    wanted = COMMIT + "".join(p.read_text() for p in patches)
    if done.exists() and done.read_text() == wanted:
        return source
    source.mkdir(parents=True, exist_ok=True)

    def git(*arguments):
        subprocess.run(["git", *arguments], cwd=source, check=True)

    if not (source / ".git").exists():
        git("init", "-q")
    git("fetch", "-q", "--depth", "1", SIMAVR, COMMIT)
    git("checkout", "-q", "--force", COMMIT)
    for patch in patches:
        git("apply", str(patch))
    done.write_text(wanted)
    return source


def build() -> Path:
    source = fetch() / "simavr"
    compiler = os.environ.get("CC", "cc")
    folders = [HERE, HERE / "simavr", source / "sim", source, source / "cores"]
    include = [f"-I{folder}" for folder in folders]
    files = [p for p in sorted((source / "sim").glob("*.c")) if p.name not in LEFT_OUT]
    files += [source / "cores" / f"sim_{core}.c" for core in CORES]
    files += [HERE / "kisim.c", HERE / "avr.c", HERE / "buses.c"]
    objects = WORK / "objects"
    objects.mkdir(exist_ok=True)

    def compile_one(path: Path) -> str:
        output = objects / f"{path.stem}.o"
        quiet = [] if path.parent == HERE else ["-w"]
        command = [compiler, *FLAGS, *quiet, *include, "-c", str(path), "-o", str(output)]
        subprocess.run(command, check=True)
        return str(output)

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        compiled = list(pool.map(compile_one, files))
    native.BUNDLED.parent.mkdir(exist_ok=True)
    subprocess.run(
        [compiler, "-shared", "-s", "-o", str(native.BUNDLED), *compiled, "-lm"], check=True
    )
    return native.BUNDLED


if __name__ == "__main__":
    path = build()
    print(f"Built {path} ({path.stat().st_size // 1024} KB)")
