import ast
from expression import evaluate
src=open('expression.py').read(); tree=ast.parse(src)
assert not any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='eval' for n in ast.walk(tree))
cases={'1':1,'1+2':3,'2+3*4':14,'(2+3)*4':20,'-2*3':-6,'--2':2,'1-2-3':-4,'8/2/2':2,'3.5+.5':4,' 2 + 1 ':3,'-(1+2)':-3,'4*-2':-8,'1--2':3,'0':0,'2*(3+(4*2))':22,'10/4':2.5}
for e,v in cases.items(): assert evaluate(e)==v, e
for e in ['', '1+', '(2', '2 3', 'x', '1+*2', '2)', '()']:
 try: evaluate(e)
 except ValueError: pass
 else: raise AssertionError(e)
