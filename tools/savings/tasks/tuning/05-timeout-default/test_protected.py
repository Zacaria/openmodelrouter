import config
from pathlib import Path
assert config.timeout() == config.DEFAULT_TIMEOUT == 60
assert '60 seconds' in Path('README.md').read_text()
assert '30 seconds' not in Path('README.md').read_text()
