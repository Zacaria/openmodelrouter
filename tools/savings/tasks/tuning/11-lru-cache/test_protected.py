from cache import LRUCache
c=LRUCache(2); c.put('a',1); c.put('b',2); assert c.get('a')==1; c.put('c',3); assert c.get('b')==-1; assert len(c)==2
c.put('a',4); c.put('d',5); assert c.get('c')==-1 and c.get('a')==4
z=LRUCache(0); z.put(1,2); assert len(z)==0 and z.get(1)==-1
