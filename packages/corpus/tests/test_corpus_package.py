"""Checks on the package itself."""

from importlib.resources import files


def test_package_ships_its_type_marker() -> None:
    assert (files("niyam_corpus") / "py.typed").is_file()
