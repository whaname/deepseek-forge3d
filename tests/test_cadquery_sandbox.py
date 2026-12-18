from __future__ import annotations

import pytest

from forge3d.backends.cadquery_backend import (
    CADScriptError,
    default_bracket_script,
    validate_cad_script,
)
from forge3d.schema import Constraints


VALID = """import cadquery as cq
import math
result = cq.Workplane("XY").box(10, 20, 3)
"""


def test_valid_script_passes():
    validate_cad_script(VALID)
    validate_cad_script(default_bracket_script(Constraints(dimensions_mm={"width": 80, "depth": 40, "height": 6})))


@pytest.mark.parametrize(
    "script",
    [
        "import os\nresult = 1\n",
        "from subprocess import run\nresult = 1\n",
        "import cadquery as cq\nx = cq.__class__\n",
        "eval('1+1')\nresult = 1\n",
        "result = open('/etc/passwd').read()\n",
        "def f():\n    global x\n    x = 1\nresult = 1\n",
        "result = getattr(1, 'real')\n",
        "import cadquery\nx = (1).__class__\n",
    ],
)
def test_dangerous_scripts_rejected(script):
    with pytest.raises(CADScriptError):
        validate_cad_script(script)


def test_script_size_limit():
    with pytest.raises(CADScriptError):
        validate_cad_script("result = 1\n" + "#" * 25_000)
    with pytest.raises(CADScriptError):
        validate_cad_script("import numpy\nresult = 1\n")


def test_syntax_error_rejected():
    with pytest.raises(CADScriptError):
        validate_cad_script("result = (")
