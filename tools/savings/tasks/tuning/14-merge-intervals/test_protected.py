from intervals import merge
import copy
for data,expected in [([],[]), ([[3,4],[1,2]],[[1,2],[3,4]]), ([[1,3],[3,5]],[[1,5]]), ([[1,9],[2,3],[4,10]],[[1,10]]), ([[5,7],[1,2],[2,6]],[[1,7]])]:
 original=copy.deepcopy(data); assert merge(data)==expected; assert data==original
