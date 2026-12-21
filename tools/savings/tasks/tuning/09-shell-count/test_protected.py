import subprocess, tempfile
from pathlib import Path
def run(p): return subprocess.check_output(['bash','count_py_lines.sh',str(p)], text=True).strip()
assert run('sample') == '5'
with tempfile.TemporaryDirectory(dir='.') as d:
 p=Path(d); assert run(p)=='0'; (p/'one.py').write_text('x\ny\n'); assert run(p)=='2'
