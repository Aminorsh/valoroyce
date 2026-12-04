"""Every module compiles, including those no test imports (the overlay needs
Qt, so a syntax error in it would otherwise reach the user unnoticed)."""

import compileall
from pathlib import Path

import valoroyce


def test_every_module_compiles():
    src = Path(valoroyce.__file__).parent
    assert compileall.compile_dir(src, quiet=1, force=True, legacy=False)
