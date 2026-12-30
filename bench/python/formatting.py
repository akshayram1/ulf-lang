def width(n: int) -> int:
    s = 0
    for i in range(n):
        s += len(f"{i:,}")
    return s

print(width(30000))
