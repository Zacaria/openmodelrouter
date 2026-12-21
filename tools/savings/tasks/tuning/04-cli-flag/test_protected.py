import subprocess, sys
def run(*args): return subprocess.run([sys.executable,'greet.py',*args],capture_output=True,text=True,check=True)
a=run('Ada'); b=run('--verbose','Ada')
assert a.stdout == b.stdout == 'Hello, Ada\n'
assert a.stderr == '' and b.stderr == 'Greeting generated\n'
