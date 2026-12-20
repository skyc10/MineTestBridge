"""Bundle the same action catalog as the server in wheels built from the full checkout."""

from pathlib import Path
from shutil import copyfile

from setuptools import setup
from setuptools.command.build_py import build_py


class ContractBuild(build_py):
    def run(self):
        super().run()
        source = Path(__file__).resolve().parents[1] / "protocol/actions.json"
        if not source.is_file():
            raise FileNotFoundError("build from a checkout containing protocol/actions.json")
        copyfile(source, Path(self.build_lib) / "mtb/actions.json")


setup(cmdclass={"build_py": ContractBuild})
