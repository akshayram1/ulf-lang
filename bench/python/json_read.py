import json
from typing import TypedDict

class Entry(TypedDict):
    count: int

def read() -> int:
    s = 0
    for i in range(10000):
        entry: Entry = json.loads('{"count": 12}')
        s += entry["count"]
    return s

print(read())
