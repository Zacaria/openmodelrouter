from email_validation import is_valid_email
for s in ['a.b+tag@example.co.uk','alice@example.com','x-y@foo-bar.io']: assert is_valid_email(s), s
for s in ['', 'a@@x.com','a b@x.com','a@localhost','.a@x.com','a@.com']: assert not is_valid_email(s), s
