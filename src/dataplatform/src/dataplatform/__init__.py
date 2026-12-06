"""Shared library of the data platform (see src/dataplatform/README.md)."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("dataplatform")
except PackageNotFoundError:  # running from a source checkout without installing
    __version__ = "0.0.0"
