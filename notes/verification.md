# Verification

`ulf check` turns each function into questions for the Z3 solver, for all inputs at once.

## What "proved" means

For every input allowed by `requires`: the `ensures` rules hold when the function returns, and it does not stop because of overflow,
division by zero, a list position, a conversion that does not fit, or a negative list size.

## What it does not cover

- Endless loops. A function that never returns can "prove" any `ensures`. So ulf also tries to prove that each function ends:
  `ends` in `ulf check --json`, and "not proved: that it ever ends" in the text.
- Running out of memory or stack.
- C# lists longer than .NET allows (2,147,483,647 items). The program still checks this while running.
- Mistakes in ulf, Z3, Blood or Clang. This is not a machine-checked proof of the compiler.

## How it stays honest

- Anything it does not understand counts as "could be anything". That can lose a proof, but not create a false one.
- After a function call, only the function's `ensures` is known.
- It guesses simple facts about loops and keeps only those it can prove. A wrong guess is dropped.
- An example is shown only when the path to it contains no unknowns.
- What the solver cannot decide, a small interpreter tries on many inputs. It can only turn "not known" into "broken", never into "proved", and `tests/fuzz.py` runs each such input in the built program.
- Loose rules are pointed out: ulf asks whether two different answers would both pass.
- `requires` rules that can never be true are an error, because they would make everything "proved".
- `tests/fuzz.py` writes random functions, asks the verifier, then runs the ones it calls safe on many inputs. This tests the claims; it does not prove them.

## Trusting proofs for speed

`--trust-proofs` removes a `+`, `-` or `*` check only when that one check was proved. A time-out is not a proof. Rules are not checked while a normal
program runs, so if any rule in the file is unproved, nothing is removed. List positions, division and conversions always keep their checks,
so a prover bug could give a wrong number, but not read outside a list.

## Mistakes found so far

- Fixed 29 December 2026: numbers in rules have no size limit, but the result of `|`, `&` and `^` in a rule was treated as 64-bit.
  A rule like `(a * a * a | 1) < 0` could wrongly be called proved. Two tests now cover it.

## Compared with Blood

Blood's own prover removes run-time checks it can show are not needed. Its docs call it "a certificate-checking verifier, not a proof assistant",
and Blood's `requires` and `ensures` are checked while the program runs. ulf adds proofs of your own rules before the program runs.

## Files and JSON

- What a file or a JSON text holds is never proved. For the prover it can be any value of the type, and reading the same file twice can give two different answers.
- Every function that touches a file or reads JSON therefore stays `open`, with one warning about files and one for each place that reads JSON.
- What the code does afterwards can be proved: after `if n < 0: return 0`, the prover knows that `n` is not negative.
- Put the calculation in a function of its own, without files or JSON. That function can be `proved`.

## Requests

- What a server answers is never proved. Two equal requests can give two different answers, a header or an environment variable can be missing, and every request can fail.
- The only thing known is the range of the status: 200 to 299 for an answer in Python (every other one is an error there), 200 to 999 elsewhere.
- Every function that sends a request stays `open`. ulf stops, also inside a `try`, for an address, header or answer that it cannot treat as the real language does.
- `ulf/net.c` is not proved. `tests/net_tests.py` runs it with memory checks against a server that misbehaves, and compares its numbers with those of libcurl.
- `ulf/pkg.c` and the two hosts are not proved. `tests/pkg_tests.py` runs the C part with memory checks, and compares programs with real Python and Node, also with packages that crash, exit or give wrong types.

## Errors and empty values

- `ensures` is a promise about returning. If an error leaves the function, there is no result and the rule says nothing. `ulf check` adds a note to every such function.
- An error can come at any point of a `try`. So in a handler everything the body may change is unknown, and nothing the prover learned inside the body is used there.
- An error that nothing in the main code catches is reported as a place where the program can stop.
- A value that can be empty is, for the prover, "is there a value" and the value. `x!` and `.Value` must be proved not empty.
- `tests/fuzz_error_proofs.py` writes random functions with random rules, and runs them in real Python: a proved rule must never be seen broken. A copy of ulf with a mistake put into this part on purpose was caught by it and by the fixed tests.

## Dictionaries, structs and nested lists

- A dictionary is, for the prover, "which keys are there", "the value of each key" and a size. It proves that a key is present, what was stored, and how the size changes.
- A struct is one value per field. A loop that changes one field does not make the prover forget the others. After a call that changes a struct, only the `ensures` rules of that function are known.
- During a loop over a dictionary, the prover knows the current key is present, but not in which order keys come, or that each comes once.
- A wrong rule about a dictionary is often reported as "not proved" instead of with an example input.
- `ulf same` and libraries do not take these types yet, and say so.

## Texts

- For the prover a text is a number: equal numbers mean equal texts. It also knows the length, which parts a joined text has, and what the texts in the program say.
- It can prove rules with `==`, the length, joining, "contains", "starts with", "ends with", `find`, upper and lower case, and cutting off spaces. The last three only as "the same as in the code".
- It does not know the text that a loop builds, or what `replace`, `split` and slices give, except how long some of these are.
- When a rule uses only `==` and lengths, a mistake is shown with an example text. A wrong rule about joining or "contains" is reported as "not proved", and `ulf build` then only warns.
- `tests/text_proof_tests.py` writes random functions with random rules and compares them with real Python: a proved rule must never be seen broken, and every example must really break its rule.
