from pathlib import Path
import os,sys,subprocess,json,time
from viper import _subprocess as child
from tests.test_portable_rational import _formula,_constant
top=Path(os.environ["temp"])
base=top/'one'/'lean'
raw=(base/'CheckCoordinates.lean').read_text()
p=top/'TimedCoordinates.lean'
source=raw.replace('  let input ←', '''  let start ← IO.monoNanosNow
  IO.eprintln "ENTER"
  let input ←''').replace('  let fixtures ←','''  let got ← IO.monoNanosNow
  let fixtures ←''').replace('  IO.println (Json.arr (← IO.ofExcept (fixtures.mapM probe))).compress','''  let result := (Json.arr (← IO.ofExcept (fixtures.mapM probe))).compress
  IO.println result
  let done ← IO.monoNanosNow
  IO.eprintln s!"WORK {got-start} {done-got}"''')
if not p.exists():p.write_text(source)
assert p.read_text()==source
x=[dict(names=['green','blue'],cells=[_formula(_constant(3,7)),_formula(_constant(-5,9))],queries=['blue','green','unknown'])]
body=json.dumps(x)
def go(name, launch,expect):
    start=time.perf_counter()
    proc=child.Popen(['/bin/sh','-c','echo BRIDGE >&2; exec "$@"','marker',*launch], cwd=base,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    proc.stdin.write(body)
    proc.stdin.close()
    stages={}
    for msg in proc.stderr:
        t=time.perf_counter()-start
        print(name,round(t,4),msg.rstrip(),flush=True)
        if msg.strip() in ('BRIDGE','LAKE','ENTER'): stages[msg.strip()]=t
    result=proc.stdout.read()
    assert proc.wait()==0,result
    if expect:assert json.loads(result)==[[[-5,9],[3,7],None]],result
    print(name,'total',round(time.perf_counter()-start,4),flush=True)
go('timed', ['lake','env','/bin/sh','-c','echo LAKE >&2; exec lean --run "$1"','marker',str(p)],True)
go('original',['lake','env','lean','--run','CheckCoordinates.lean'],True)

