from counter import Counter
from threading import Thread
c=Counter()
def worker():
 for _ in range(3000): c.increment()
ts=[Thread(target=worker) for _ in range(8)]
for t in ts: t.start()
for t in ts: t.join()
assert c.value==24000, c.value
