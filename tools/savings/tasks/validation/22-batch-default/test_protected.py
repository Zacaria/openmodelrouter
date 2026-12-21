from app import batch_size
from pathlib import Path
assert batch_size()==64 and batch_size(3)==3 and batch_size(0)==0
assert '64' in Path('README.md').read_text() and '16' not in Path('README.md').read_text()
