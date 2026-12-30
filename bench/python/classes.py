class Point:
    def __init__(self, x: int, y: int):
        self.x = x
        self.y = y

    @property
    def norm2(self) -> int:
        return self.x * self.x + self.y * self.y

def distance() -> int:
    s = 0
    for i in range(100000):
        p = Point(i, 3)
        s += p.norm2
    return s

print(distance())
