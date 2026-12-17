import numpy as np,time,os,statistics,math,sys
from pathlib import Path
from pipeline import Inventory,admit,LIB,pd,COEF,statistics as stats,numpy_products
from viper import _portable_radix as rd
inv=Inventory(admit(Path(os.environ["DATA"])))
def batch(n):
 return rd.prepare32(inv.x, [(g, None) for g in inv.groups], inv.edges, uses=64, lanes=n)
def bench(f):
 a=[]
 for _ in range(15):
    t=time.perf_counter_ns()
    for j in range(6):x=f()
    a.append((time.perf_counter_ns()-t)/6000)
 return round(statistics.median(a),2)
b=batch(8)
def captured(run): return {key:c.cell_contents for key,c in zip(run.__code__.co_freevars,run.__closure__)}
x=captured(b.run)['data'][0]
print(b.decision.selected, x.shape, x.min(),x.max(), b.denominator)
print('zero',np.mean(x==0),'bits',int(np.abs(x).max()).bit_length(),np.unique([len(g) for g in inv.groups],return_counts=True))
f=np.gcd.reduce(np.abs(x),axis=1)
print('rowgcd',np.unique(f,return_counts=True));y=x//np.maximum(f[:,None],1)
col=np.maximum(np.gcd.reduce(np.abs(y),axis=0),1)
print('bits row, col',int(np.abs(y).max()).bit_length(),np.quantile(np.max(np.abs(y//col),axis=0),[0,.1,.5,.8,.99,1]))
for n in (1,2,4,6,8,10,12,16):
 p=batch(n);print(n,bench(p.run),flush=True)
raw=b.run();den,run=pd.projection(LIB,b,inv.jobs,COEF,2);table=run()
from dataclasses import replace
q=pd.projection(LIB,replace(b,run=lambda:raw),inv.jobs,COEF,2)[1]
groups=pd.Grouping(inv.mask)
print('raw projected',bench(q),'stats',bench(lambda:stats(groups,table)), 'gram',bench(numpy_products(inv,'gram',[])))
np.savez('sandbox/operands.npz',x=x,pairs=inv.edges,raw=raw)
