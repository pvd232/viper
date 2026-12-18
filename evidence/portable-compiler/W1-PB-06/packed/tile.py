"""Measure the fixed-work choices, preserving every requested product."""
import numpy as np,ctypes as ct,random,time,statistics,json
from pathlib import Path
lib=ct.CDLL('./sandbox/tile.so')
lib.trial.argtypes=[ct.c_void_p]*2+[ct.c_size_t]*4+[ct.c_void_p]
lib.trial.restype=None
data=np.load("sandbox/operands.npz")
x,p,raw=data["x"],data["pairs"],data["raw"]
out=np.empty_like(raw)
base=np.column_stack([p,np.arange(len(p))])
sorted_pairs=base[np.lexsort((p[:,1],p[:,0]))].copy()
choices={(t,n): [] for t in (0,1,2,4) for n in (1,4,8,16,32)}
rng=random.Random(1978)
for r in range(16):
 for t,n in rng.sample(list(choices),len(choices)):
  pairs=base if t==0 else sorted_pairs
  args=x.ctypes.data,pairs.ctypes.data,x.shape[1],len(p),n,t,out.ctypes.data
  t0=time.perf_counter_ns()
  for _ in range(4):lib.trial(*args)
  ns=(time.perf_counter_ns()-t0)//4
  assert np.array_equal(raw,out)
  if r: choices[t,n].append(ns)
print({str(k):round(statistics.median(v)/1e3) for k,v in choices.items()})
Path('evidence/tiles.json').write_text(json.dumps({str(k):v for k,v in choices.items()}))
