"""Parts from the user's own files, in the `models` folder beside KiSim's settings.

A file there is just like a module in KiSim's library: it has a KIND, or a KINDS tuple. To add
part numbers to a family KiSim has, it can instead have VARIANTS, by role:

    VARIANTS = {"tempsensor": (Variant("TMP37", slope=0.02, ...),)}

These files run as ordinary Python, with all the user can do, so KiSim only ever looks in that
one folder, which the user fills. It never loads any from beside a schematic: opening someone's
project must not run their code.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from kisim import library
from kisim.library import checks
from kisim.library.kind import Kind
from kisim.library.variant import Family


class ModelFileError(Exception):
    """What is wrong with a file of the user's, one problem a line."""


def load(folder: Path) -> list[str]:
    """Use KiSim's parts and those in `folder`. A file with a problem is left out whole; returns
    what to tell the user about each."""
    kinds = {kind.role: kind for kind in library.BUILT_IN}
    messages = []
    try:
        paths = sorted(p for p in folder.glob("*.py") if not p.name.startswith("_"))
    except OSError:
        paths = []
    for path in paths:
        try:
            kinds.update((kind.role, kind) for kind in read(path, kinds))
        except ModelFileError as error:
            messages.append(f"{path} was left out:\n{error}")
    library.use(kinds.values())
    return messages


def read(path: Path, known: dict[str, Kind] | None = None) -> list[Kind]:
    """The kinds a file adds to those `known` by role (KiSim's own by default), or changes by
    adding variants. Raises ModelFileError."""
    known = known or {kind.role: kind for kind in library.BUILT_IN}
    module = _run(path)
    added = list(getattr(module, "KINDS", ()))
    if hasattr(module, "KIND"):
        added.append(module.KIND)
    variants = getattr(module, "VARIANTS", {})
    if not added and not variants:
        raise ModelFileError("  it has no KIND, KINDS or VARIANTS")

    problems = []
    kinds: list[Kind] = []
    for kind in added:
        found = checks.problems(kind)
        name = getattr(kind, "role", "") or repr(kind)
        if not found and (kind.role in known or kind.role in {k.role for k in kinds}):
            found = ["there is already a part with this role"]
        problems += [f"{name}: {problem}" for problem in found]
        if not found:
            kinds.append(kind)
    for role, more in dict(variants).items():
        family = known.get(role)
        if not isinstance(family, Family):
            problems.append(f"VARIANTS: KiSim has no family '{role}'")
            continue
        extended = family.with_variants(more)
        names = [variant.name.lower() for variant in extended.variants]
        repeated = sorted({name for name in names if names.count(name) > 1})
        found = [f"there is already a {name}" for name in repeated] or checks.problems(extended)
        for variant in more:
            if not variant.stock:  # a row without a symbol is only reached by KiSim.Part
                found += checks.variant_problems(extended, variant)
        problems += [f"{role}: {problem}" for problem in found]
        if not found:
            kinds.append(extended)

    taken = {
        symbol: kind.role
        for kind in known.values()
        if kind.role not in {k.role for k in kinds}
        for symbol in kind.stock
    }
    for kind in kinds:
        for symbol in sorted(kind.stock):
            if taken.setdefault(symbol, kind.role) != kind.role:
                problems.append(f"{kind.role}: {symbol} is already a {taken[symbol]}")
    if problems:
        raise ModelFileError("\n".join(f"  {problem}" for problem in problems))
    return kinds


def _run(path: Path):
    name = f"kisim_user_models.{path.stem}"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ModelFileError("  it is not a Python file")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # as dataclasses and the checks look a class's module up
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as error:  # noqa: BLE001 - it is the user's code
        del sys.modules[name]
        raise ModelFileError(f"  {type(error).__name__}: {error}") from None
    return module
