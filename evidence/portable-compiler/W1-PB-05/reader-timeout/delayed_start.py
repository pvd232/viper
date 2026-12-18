"""Exercise a launch delay longer than the old deadline, using real Lean."""
import os,shutil,time,tempfile
from pathlib import Path
from tests.test_portable_verification import run_lean_reader
from tests.test_portable_rational import _formula,_constant
lake=shutil.which("lake")
assert lake
data=[dict(names=['z','a'],cells=[_formula(_constant(-2,3)),_formula(_constant(7,9))],queries=['a','z','missing'])]
with tempfile.TemporaryDirectory() as temp:
    shim=Path(temp,"lake")
    shim.write_text('#!/bin/sh\nsleep 31\nexec "$REAL_LAKE" "$@"\n')
    shim.chmod(0o700)
    os.environ['REAL_LAKE']=lake
    os.environ['PATH']=temp+os.pathsep+os.environ['PATH']
    t=time.monotonic()
    result=run_lean_reader("CheckCoordinates.lean",data)
    elapsed=time.monotonic()-t
    assert elapsed>=31 and result==[[[7,9],[-2,3],None]],(elapsed,result)
    print(f"PASS. Injected 31 seconds before executing {lake}. Observed {elapsed:.3f}s. Result {result!r}")
