from pagination import paginate
assert paginate(list(range(7)), 1, 3) == [0,1,2]
assert paginate(list(range(7)), 2, 3) == [3,4,5]
assert paginate(list(range(7)), 3, 3) == [6]
assert paginate([], 1, 3) == []
