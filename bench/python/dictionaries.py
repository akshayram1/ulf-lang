def counts(n: int) -> int:
    hist: dict[int, int] = {}
    for i in range(n):
        k = i % 50
        hist[k] = hist.get(k, 0) + 1
    return hist.get(10, 0)

print(counts(50000))
