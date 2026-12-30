# POST /discount handler only. Transport is measured in the server phase.
# requires: 0 <= price <= 1000000 and 0 <= off <= 100
# ensures: result >= 0 and result <= price
def discount(price: int, off: int) -> int:
    return price - price * off // 100

def post_discount(price: int, off: int = 10) -> dict[str, int]:
    if price < 0 or price > 1000000 or off < 0 or off > 100:
        return {"error": 400}
    return {"total": discount(price, off)}

print(post_discount(1250)["total"])
