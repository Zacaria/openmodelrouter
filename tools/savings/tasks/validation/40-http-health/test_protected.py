import json,threading,http.client
from http.server import HTTPServer
from server import Handler
s=HTTPServer(('127.0.0.1',0),Handler); t=threading.Thread(target=s.serve_forever,daemon=True); t.start()
try:
 c=http.client.HTTPConnection('127.0.0.1',s.server_port,timeout=3); c.request('GET','/health'); r=c.getresponse(); body=r.read(); assert r.status==200 and json.loads(body)=={'ok':True}; assert int(r.getheader('Content-Length'))==len(body); assert r.getheader('Content-Type').startswith('application/json')
 c.request('GET','/other'); r=c.getresponse(); r.read(); assert r.status==404; c.close()
finally: s.shutdown(); t.join(); s.server_close()
