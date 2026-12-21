import sqlite3
from app import balances
c=sqlite3.connect(':memory:'); c.executescript('CREATE TABLE accounts(id INTEGER PRIMARY KEY); CREATE TABLE transactions(account_id INTEGER, amount INTEGER); INSERT INTO accounts VALUES(1),(2),(3); INSERT INTO transactions VALUES(1,5),(1,-2),(2,-7);')
assert balances(c)=={1:3,2:-7,3:0}; assert c.execute('select count(*) from transactions').fetchone()[0]==3
c.execute('DELETE FROM transactions'); assert balances(c)=={1:0,2:0,3:0}
