import threading,time
from concurrent.futures import ThreadPoolExecutor
from app import Memo
m=Memo(); lock=threading.Lock(); count=[0]; gate=threading.Barrier(8)
def loader():
 with lock: count[0]+=1
 time.sleep(.08); return 41
def call(_): gate.wait(); return m.get('x',loader)
with ThreadPoolExecutor(max_workers=8) as pool: assert list(pool.map(call,range(8)))==[41]*8
assert count[0]==1 and m.get('x',lambda:0)==41
m2=Memo(); barrier=threading.Barrier(2)
def two(k): return m2.get(k,lambda:(barrier.wait(timeout=2),k)[1])
with ThreadPoolExecutor(max_workers=2) as p: assert sorted(p.map(two,['a','b']))==['a','b']
m3=Memo()
def bad(): raise ValueError('bad')
try: m3.get('a',bad); assert False
except ValueError: pass
assert m3.get('a',lambda:7)==7
m4=Memo(); entered=threading.Event(); release=threading.Event(); calls=[0]
def failing():
 with lock: calls[0]+=1
 entered.set(); assert release.wait(2); raise LookupError('failed')
def worker():
 try: m4.get('bad',failing)
 except LookupError as e: return str(e)
 return 'unexpected success'
with ThreadPoolExecutor(max_workers=5) as p:
 first=p.submit(worker); assert entered.wait(2)
 others=[p.submit(worker) for _ in range(4)]
 time.sleep(.1); release.set()
 assert [f.result(timeout=2) for f in [first,*others]]==['failed']*5
assert calls[0]==1 and m4.get('bad',lambda:9)==9
