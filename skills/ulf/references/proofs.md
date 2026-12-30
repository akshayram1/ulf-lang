# Proof examples

All of these are proved by `ulf check`.

## No crash in a binary search

The two limits are what the prover needs. It finds the facts about `lo` and `hi` by itself.

```text
use c
// requires: n >= 0
// requires: n <= 1000000
int find(const int xs[], int n, int want) {
    int lo = 0, hi = n - 1;
    while (lo <= hi) {
        int mid = lo + (hi - lo) / 2;
        if (mid == want) return mid;
        if (mid < want) lo = mid + 1; else hi = mid - 1;
    }
    return -1;
}
```

`xs` is not read here. If you read `xs[mid]`, C does not know how long `xs` is: ulf reports `may_stop_unproven`, and checks the position while running.
In Python, JS and C# the length is known, so add `requires: n <= len(xs)` in that language's form.

## The biggest of two

```text
use js
// ensures: result >= a && result >= b && (result === a || result === b)
function max(a: int, b: int): int { return a > b ? a : b }
```

Say what must be true of the answer, and also that the answer is one of the inputs. Without the second part, `return 9223372036854775807` would pass.

## Counting while something shrinks

ulf does not find the link between `count` and `left` by itself. Say what both together mean:

```text
use python
# requires: debt >= 0 and debt <= 1000000000 and pay >= 1 and pay <= 1000000000
# ensures: result * pay >= debt and (result == 0 or (result - 1) * pay < debt)
def months(debt: int, pay: int) -> int:
    left = debt
    count = 0
    # invariant: count >= 0 and count * pay == debt - left and left > -pay and left <= debt
    while left > 0:
        left -= pay
        count += 1
    return count
```

## A sum of shares

`collected` knows only what the `ensures` of `share` says. So `share` must say exactly who pays one cent more.

```text
use python
# requires: total >= 0 and total <= 1000000000 and people >= 1 and people <= 1000 and i >= 0 and i < people
# ensures: result == total // people + (1 if i < total % people else 0)
def share(total: int, people: int, i: int) -> int:
    return total // people + 1 if i < total % people else total // people

# requires: total >= 0 and total <= 1000000000 and people >= 1 and people <= 1000
# ensures: result == total
def collected(total: int, people: int) -> int:
    t = 0
    # invariant: i >= 0 and i <= people and t == i * (total // people) + min(i, total % people)
    for i in range(people):
        t += share(total, people, i)
    return t
```

## Changing a list

```text
use python
# requires: len(xs) > 0
# ensures: xs[0] == v
def put(xs: list[int], v: int):
    xs[0] = v
```

After calling `put`, the caller knows only what `ensures` says. Everything else in the list counts as unknown.

## What cannot be proved yet

- Rules about every item in a list ("the list is sorted"). There is no "for all".
- That a function which calls itself ends, or that memory is enough. Loops are proved to end when something in the condition gets smaller every round.
- Exact results of decimal division, square roots, or text.
- `**` and `<<` with an amount that is not a plain number.
