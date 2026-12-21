from app import format_duration
for n,s in [(0,'0:00:00'),(59,'0:00:59'),(60,'0:01:00'),(3601,'1:00:01'),(90061,'25:01:01')]: assert format_duration(n)==s
