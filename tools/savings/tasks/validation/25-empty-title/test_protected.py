from app import display_name
assert display_name('')=='Guest' and display_name('  \t')=='Guest'
assert display_name('  Ada  ')=='Ada' and display_name('Guest')=='Guest'
