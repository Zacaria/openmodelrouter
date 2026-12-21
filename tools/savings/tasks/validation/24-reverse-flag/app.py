import argparse
p=argparse.ArgumentParser(); p.add_argument('text'); a=p.parse_args()
print(a.text)
