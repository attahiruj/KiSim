"""Compiles kisim.c into the wheel, with the computer's own C compiler (or the one CC names)."""

import sysconfig
import tempfile
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface
from setuptools._distutils.ccompiler import new_compiler
from setuptools._distutils.sysconfig import customize_compiler


class CustomBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        self._folder = tempfile.TemporaryDirectory()
        compiler = new_compiler()
        customize_compiler(compiler)
        unix = compiler.compiler_type == "unix"
        objects = compiler.compile(
            [str(Path(self.root) / "kisim.c")],
            output_dir=self._folder.name,
            extra_postargs=["-O2", "-fvisibility=hidden"] if unix else ["/O2"],
        )
        name = "kisim.so" if unix else "kisim.dll"
        library = Path(self._folder.name) / name
        compiler.link_shared_object(objects, str(library))
        build_data["force_include"][str(library)] = f"kisim_native/{name}"
        # ctypes loads it, so it suits every Python 3 on this kind of computer
        platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        build_data["tag"] = f"py3-none-{platform}"
        build_data["pure_python"] = False

    def finalize(self, version, build_data, artifact_path):
        self._folder.cleanup()
