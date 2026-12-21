from slug import slugify
for a,b in [(' Crème brûlée! ','creme-brulee'),('Hello, WORLD 42','hello-world-42'),('---',''),('Déjà__vu','deja-vu'),('','')]: assert slugify(a)==b
