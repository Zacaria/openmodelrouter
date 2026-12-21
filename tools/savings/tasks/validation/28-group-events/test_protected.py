from app import group_events
assert group_events([])=={}
a=[{'type':'b','id':1},{'type':'a','id':2},{'type':'b','id':3}]
r=group_events(a); assert r=={'b':[a[0],a[2]],'a':[a[1]]}; assert a[0]['id']==1
