# Comparing two functions

`ulf same FILE old new` answers one of three things:

- **same**: proved for every input. Both functions are also proved to end, or to run forever at exactly the same inputs.
- **DIFFERENT**: with an input, and what each function gives. Both were run on that input.
- **not proved**: no difference was found, but there is no proof. Do not read this as "same".

```text
use c
// requires: a >= 0 && b >= 0
int gcd_old(int a, int b) { while (b != 0) { int t = a % b; a = b; b = t; } return a; }

use python
def gcd_new(a: int, b: int) -> int:
    while b != 0:
        r = a % b
        a = b
        b = r
    return a
```

## What counts

- Inputs that fit the **old** function's types and its `requires`. Inputs are matched by position, not by name.
- A stop (overflow, division by zero, a value that does not fit) is an answer too: both must stop, or neither.
  So `int` in C and `int` in Python differ where C overflows. `--where-old-works` ignores inputs that stop the old function.
- If the new function's types or `requires` refuse an input that the old one takes, that is a difference.
- It compares what ulf builds from the C code. Where C itself gives no meaning, like signed overflow, ulf stops.

## How

1. A small interpreter runs both on thousands of inputs. This finds most mistakes at once.
2. Z3 then looks for a difference among all inputs. Loops at the same place are walked side by side: ulf looks for variables that stay equal,
   and proves that both loops leave in the same round and in the same way.

## Limits

Only whole numbers and true/false. No lists, decimals, text, printing or calls to other functions. Loops of a different shape, or a loop against
a formula, usually end in "not proved". An `invariant` can help. The answer relies on ulf and Z3 being correct.

`tests/fuzz_proofs.py` compares random C and Python functions and then runs about 30,000 inputs for each one that was called "same".
