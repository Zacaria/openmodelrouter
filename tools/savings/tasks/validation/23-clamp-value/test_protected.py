from app import clamp
for v,l,h,w in [(-1,0,10,0),(11,0,10,10),(4,0,10,4),(5,5,5,5),(-8,-5,-2,-5)]: assert clamp(v,l,h)==w
