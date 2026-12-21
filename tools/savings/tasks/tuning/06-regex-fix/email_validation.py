import re
def is_valid_email(value):
    return bool(re.fullmatch(r'[a-zA-Z0-9]+@[a-zA-Z0-9]+\.[a-zA-Z]+', value))
