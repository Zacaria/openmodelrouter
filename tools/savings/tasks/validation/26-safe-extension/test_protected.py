from app import is_csv
for x in ['report.csv','DATA.CSV','a.b.CsV']: assert is_csv(x)
for x in ['report.csv.bak','csv','x.csv/other','x.txt']: assert not is_csv(x)
