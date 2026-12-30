# Differences from the real languages


- Python and JavaScript whole numbers are 64-bit, and the program stops when they overflow.
- JSON is read into a type you name. A text that does not fit (missing field, `null` where the type does not allow it, `5` for a Python `float`) stops the program, where JavaScript or Python would go on.
- `try` catches the errors your code raises, missing files, broken JSON, and text that is not a number. A position outside a list, a missing key, division by zero and overflow
  still stop the program, also inside a `try`. ulf refuses `except KeyError` and similar, and says what to check instead.
- The words of a few caught errors differ from the real language: broken JSON, text that is not UTF-8, and missing files in C#. `ulf check` names the lines that show such words.
- When nothing catches an error, the program ends with a message and a failing exit code, but not the same number as in the real language.
- A value that can be empty must be checked before it is used. ulf refuses the program otherwise, also where Python would only fail while running.
- An object that was read from JSON with extra fields, or in another order, cannot be written as JSON again: the program stops instead of losing the extra fields.
- Files are UTF-8 text. Other files, and opening a file that the program still has open, stop the program.
- JavaScript whole numbers have no "minus zero", and `x % 0` stops instead of giving NaN.
- Reading outside a list, or a key that is not in a dictionary, stops the program, in every language.
- A JavaScript loop over a `Map` stops when its body adds a new key. Real JavaScript would visit that key too.
- Java: integers wrap around as in real Java, but `Math.abs(Integer.MIN_VALUE)` and `Integer.MIN_VALUE / -1` stop the program. ulf refuses code that depends on hash codes or on
  the identity of objects: `==` on `String` or on two `Integer`, and going over a `HashMap` (use `LinkedHashMap`).
- C# accepts a few constant casts that real C# refuses, like `(byte)300`.

Everything else that ulf accepts should print exactly what the real language prints. If it does not, that is a bug.
