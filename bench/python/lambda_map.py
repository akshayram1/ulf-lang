def squares(n: int) -> int:
    square = lambda x: x*x
    s = 0
    for i in range(n):
        s += square(i)
    return s

print(squares(100000))
