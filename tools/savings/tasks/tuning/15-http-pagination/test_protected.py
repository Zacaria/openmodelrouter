import json, threading, urllib.request, urllib.error
from http.server import HTTPServer
from server import Handler
s=HTTPServer(('127.0.0.1',0),Handler); t=threading.Thread(target=s.serve_forever,daemon=True); t.start()
base='http://127.0.0.1:%d/items'%s.server_port
try:
 def get(q):
  with urllib.request.urlopen(base+q,timeout=3) as r: return json.load(r)
 assert get('')=={'items':[1,2,3],'next_page':2}
 assert get('?page=2&size=4')=={'items':[5,6,7,8],'next_page':3}
 assert get('?page=3&size=4')=={'items':[9,10],'next_page':None}
 assert get('?page=99&size=4')=={'items':[],'next_page':None}
 for q in ['?page=0','?size=-1','?page=x','?size=','?page=1&page=2']:
  try: get(q)
  except urllib.error.HTTPError as e: assert e.code==400
  else: raise AssertionError(q)
finally: s.shutdown(); s.server_close(); t.join()
