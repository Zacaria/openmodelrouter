import os,subprocess,sys
from settings import load
old=dict(os.environ)
try:
 os.environ.pop('HOST',None); os.environ.pop('PORT',None); assert load()=={'host':'localhost','port':8000}
 os.environ.update(HOST='example',PORT='9021'); assert load()=={'host':'example','port':9021}
 assert subprocess.check_output([sys.executable,'main.py'],text=True)=='example:9021\n'
finally:
 os.environ.clear(); os.environ.update(old)
