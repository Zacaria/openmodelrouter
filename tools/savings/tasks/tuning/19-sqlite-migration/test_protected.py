import sqlite3, subprocess, sys, tempfile
from pathlib import Path
with tempfile.TemporaryDirectory(dir='.') as d:
 p=Path(d)/'db.sqlite'
 with sqlite3.connect(p) as db:
  db.execute('CREATE TABLE orders (id INTEGER PRIMARY KEY, shipped_at TEXT)')
  db.executemany('INSERT INTO orders VALUES (?,?)',[(1,None),(2,'2020-01-01')])
 def run(): subprocess.run([sys.executable,'migrate.py',str(p)],check=True)
 run()
 with sqlite3.connect(p) as db:
  assert db.execute('SELECT status FROM orders ORDER BY id').fetchall()==[('new',),('shipped',)]
  db.execute("UPDATE orders SET status='returned' WHERE id=2")
 run()
 with sqlite3.connect(p) as db:
  assert db.execute('SELECT status FROM orders ORDER BY id').fetchall()==[('new',),('returned',)]
  db.execute('INSERT INTO orders(id) VALUES (3)')
  assert db.execute('SELECT status FROM orders WHERE id=3').fetchone()==('new',)
