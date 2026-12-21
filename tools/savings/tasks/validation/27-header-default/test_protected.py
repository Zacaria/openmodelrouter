from app import header
assert header(None,'x')=='x' and header('','x')=='' and header('ok','x')=='ok'
