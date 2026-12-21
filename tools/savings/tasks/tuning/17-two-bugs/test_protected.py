from report import report
import copy
assert report()==[{'name':'Total','score':0}]
assert report()==[{'name':'Total','score':0}]
r=[{'name':'Z','score':4,'id':1},{'name':'A','score':4,'id':2},{'name':'A','score':4,'id':3}]; before=copy.deepcopy(r)
x=report(r); assert r==before
assert [v['name'] for v in x]==['Total','A','A','Z']
assert [v['id'] for v in x[1:3]]==[2,3]
