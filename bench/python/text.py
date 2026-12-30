def lines(n: int) -> int:
    total = 0
    for i in range(n):
        total += len("  Hello World  ".strip().lower() + str(i))
    return total

print(lines(40000))
