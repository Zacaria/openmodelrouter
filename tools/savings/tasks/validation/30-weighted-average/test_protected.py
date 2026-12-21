from app import weighted_average
assert weighted_average([1,5],[1,3])==4
assert weighted_average([],[]) is None and weighted_average([3,8],[0,0]) is None
assert weighted_average([-2,8],[4,1])==0
