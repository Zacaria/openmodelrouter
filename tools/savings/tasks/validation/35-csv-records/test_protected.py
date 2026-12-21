from app import parse_records
assert parse_records('')==[]
assert parse_records('name,note\nAda,"hello, world"\nBob,"line 1\nline 2"\n')==[{'name':'Ada','note':'hello, world'},{'name':'Bob','note':'line 1\nline 2'}]
assert parse_records('a,b\n"x""y",z\n')==[{'a':'x"y','b':'z'}]
