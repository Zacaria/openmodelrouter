import pathlib,subprocess,tempfile
with tempfile.TemporaryDirectory() as d:
 p=pathlib.Path(d)/'a b.txt'; p.write_text('first\n'); b=pathlib.Path(str(p)+'.bak')
 subprocess.run(['bash','backup.sh',str(p)],check=True); assert p.read_text()==b.read_text()=='first\n'
 p.write_text('second'); subprocess.run(['bash','backup.sh',str(p)],check=True); assert b.read_text()=='second' and p.read_text()=='second'
