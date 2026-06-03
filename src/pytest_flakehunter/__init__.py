from importlib.metadata import version, PackageNotFoundError
try:
    __version__ = version("pytest-flakehunter")
except PackageNotFoundError:
    __version__ = "dev"