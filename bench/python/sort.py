def median() -> int:
    xs: list[int] = [(i * 2971) % 5003 for i in range(5000)]
    xs.sort()
    return xs[2500]

print(median())
