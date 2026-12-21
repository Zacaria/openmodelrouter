import subprocess,sys
def run(*a): return subprocess.check_output([sys.executable,'app.py',*a],text=True)
assert run('abc')=='abc\n'
assert run('--reverse','a b!')=='!b a\n'
assert run('--reverse','')=='\n'
