import ast, copy
from orders import process_orders
source=ast.parse(open('orders.py').read())
assert len([x for x in source.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name!='process_orders'])>=3
orders=[{'id':1,'items':[{'price':10,'quantity':2},{'price':3,'quantity':1}],'discount':5},{'id':2,'items':[],'cancelled':True},{'id':3,'items':[],'discount':2}]
original=copy.deepcopy(orders)
assert process_orders(orders)==[{'id':1,'subtotal':18.0,'tax':1.8,'total':19.8},{'id':3,'subtotal':0.0,'tax':0.0,'total':0.0}]
assert orders==original
assert process_orders([{'id':4,'items':[{'price':4,'quantity':2}]}],0.25)[0]['total']==10
assert process_orders([])==[]
