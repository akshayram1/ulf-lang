def multiples(n: int) -> int:
    s = 0
    for i in range(n):
        if i % 7 == 0:
            s += i
    return s

print(multiples(2000000))
