import ast
from diff import unified_diff
tr=ast.parse(open('diff.py').read())
assert not any(isinstance(n,ast.Import) and any(a.name=='difflib' for a in n.names) or isinstance(n,ast.ImportFrom) and n.module=='difflib' for n in ast.walk(tr))
cases=[([],[],''),(['a'],['a'],' a\n'),([],['x','y'],'+x\n+y\n'),(['x','y'],[],'-x\n-y\n'),(['a','b'],['a','c'],' a\n-b\n+c\n'),(['a','b'],['b','a'],'-a\n b\n+a\n')]
for a,b,want in cases: assert unified_diff(a,b)==want
