import json,pathlib
assert pathlib.Path('answer.txt').read_text() == json.loads(pathlib.Path('config.json').read_text())['service']['release']+'\n'
