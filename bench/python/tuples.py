def ordered(a: int, b: int) -> tuple[int, int]:
    if a < b:
        return a, b
    return b, a

lo, hi = ordered(32, 7)
print(lo, hi)
