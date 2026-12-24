"""The `kisim` command that comes with KiSim's PyPI package: puts the plugin into KiCad.

    kisim install      copy the plugin into KiCad's plugin folder, or update it
    kisim uninstall    remove that copy
    kisim check-model  check a file with parts of your own (see docs/parts.md)

KiCad runs a plugin from its plugin folder, in an environment it makes from the plugin's
requirements.txt, so installing the PyPI package alone does not add KiSim to KiCad. This only
needs the standard library, so the PyPI package has no dependencies of its own.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path

from kisim import __version__

MINIMUM = 11  # the oldest KiCad that runs KiSim
IDENTIFIER = "dev.kisim.kisim"  # plugin.json's
FOLDER = "kisim"  # not the PCM's name for it, which kisim.kicad.libraries treats differently
PCM_FOLDER = IDENTIFIER.replace(".", "_")
PACKAGE = Path(__file__).resolve().parent
PARTS = ("plugin.json", "requirements.txt", "LICENSE", "actions", "resources")


class InstallError(Exception):
    """Why the plugin was left as it was, in words for the user."""


def kicad_documents() -> Path:
    """The folder holding a folder per KiCad version, found as KiCad finds it."""
    name = "kicad" if platform.system() == "Linux" else "KiCad"
    if os.environ.get("KICAD_DOCUMENTS_HOME"):
        return Path(os.environ["KICAD_DOCUMENTS_HOME"]) / name
    if platform.system() == "Linux":
        data = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        return Path(data) / name
    return Path.home() / "Documents" / name


def plugins_folder() -> Path:
    """The plugin folder of the newest KiCad that has been run here."""
    documents = kicad_documents()
    versions = []
    for path in documents.glob("*.*"):
        major, _, minor = path.name.partition(".")
        if path.is_dir() and major.isdigit() and minor.isdigit() and int(major) >= MINIMUM:
            versions.append((int(major), int(minor), path))
    if not versions:
        raise InstallError(
            f"No KiCad {MINIMUM} folder in {documents}. Run KiCad {MINIMUM} once, or pass its "
            "plugin folder with --plugins-dir."
        )
    return max(versions)[2] / "plugins"


def install(plugins: Path) -> Path:
    """Copy the plugin into `plugins`, replacing an earlier copy. Returns its folder."""
    target = plugins / FOLDER
    _check_ours(target)
    packaged = plugins.parent / "3rdparty" / "plugins" / PCM_FOLDER
    if packaged.exists():
        raise InstallError(
            f"KiSim is already installed through KiCad's Plugin and Content Manager, in\n"
            f"{packaged}\nUninstall it there first, or KiCad would show KiSim twice."
        )
    bundled = PACKAGE / "_plugin"  # where the wheel keeps PARTS
    source = bundled if bundled.is_dir() else PACKAGE.parent
    plugins.mkdir(parents=True, exist_ok=True)
    # Made complete beside the target first, so a failed copy leaves the old plugin working
    with tempfile.TemporaryDirectory(prefix=".kisim-", dir=plugins) as temporary:
        new = Path(temporary) / "new"
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "_plugin")
        shutil.copytree(PACKAGE, new / "kisim", ignore=ignore)
        for name in PARTS:
            if (source / name).is_dir():
                shutil.copytree(source / name, new / name, ignore=ignore)
            else:
                shutil.copy(source / name, new / name)
        if target.exists():
            target.rename(Path(temporary) / "old")
        new.rename(target)
    return target


def uninstall(plugins: Path) -> Path:
    """Remove the copy `install` made. Returns the folder it was in."""
    target = plugins / FOLDER
    _check_ours(target)
    if not target.exists():
        raise InstallError(f"KiSim is not installed in {plugins}.")
    shutil.rmtree(target)
    return target


def _check_ours(target: Path) -> None:
    """Refuse to touch a development link, or a folder that is not KiSim's."""
    if target.is_symlink():
        raise InstallError(f"{target} is a link to a development copy. Remove the link first.")
    if not target.exists():
        return
    try:
        manifest = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
        ours = manifest["identifier"] == IDENTIFIER
    except (OSError, ValueError, KeyError, TypeError):
        ours = False
    if not ours:
        raise InstallError(f"{target} exists and is not KiSim. Move it away first.")


def check_model(path: Path) -> int:
    """Say what is wrong with a file of the user's own parts, or what it adds."""
    from kisim.library import user

    try:
        kinds = user.read(path)
    except user.ModelFileError as error:
        print(f"{path}:\n{error}", file=sys.stderr)
        return 1
    print(f"{path} is fine. It gives: {', '.join(kind.role for kind in kinds)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kisim",
        description="Install the KiSim plugin into KiCad, remove it, or check a model.",
    )
    parser.add_argument("--version", action="version", version=f"KiSim {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("install", "copy the plugin into KiCad, or update it"),
        ("uninstall", "remove the plugin from KiCad"),
    ):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument(
            "--plugins-dir",
            type=Path,
            help="KiCad's plugin folder (default: that of the newest KiCad found)",
        )
    text = "check a file with parts of your own"
    command = commands.add_parser("check-model", help=text, description=f"{text}. Runs the file.")
    command.add_argument("file", type=Path)
    options = parser.parse_args(argv)
    if options.command == "check-model":
        return check_model(options.file)
    try:
        plugins = options.plugins_dir or plugins_folder()
        if options.command == "install":
            print(f"Installed KiSim {__version__} in {install(plugins)}")
            print("Tick Preferences > Plugins > Enable KiCad API in KiCad, then restart KiCad.")
        else:
            print(f"Removed {uninstall(plugins)}. Restart KiCad.")
    except (InstallError, OSError) as error:
        print(f"kisim: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
