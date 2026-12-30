def unique() -> int:
    ids = {0}
    for i in range(50000):
        ids.add(i % 1000)
    return len(ids)

print(unique())
