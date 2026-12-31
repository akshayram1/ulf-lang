"""math and time from the system's own C library, so the answers are the same bits as Python's."""

# name: how many numbers it takes. Every one gives a float.
SYS = {"m_sin": 1, "m_cos": 1, "m_tan": 1, "m_atan": 1, "m_exp": 1, "m_log": 1, "m_log2": 1, "m_log10": 1, "m_logb": 2, "m_pow": 2,
       "now": 0, "tick": 0}
MATH = ("sin", "cos", "tan", "atan", "exp", "log", "log2", "log10", "pow")
CLOCKS = {"time.time": "now", "time.perf_counter": "tick", "time.monotonic": "tick"}
WHY = {"m_sin": "math.sin of infinity is an error", "m_cos": "math.cos of infinity is an error", "m_tan": "math.tan of infinity is an error",
       "m_exp": "math.exp can get too big", "m_log": "math.log needs a number above zero", "m_log2": "math.log2 needs a number above zero",
       "m_log10": "math.log10 needs a number above zero", "m_logb": "math.log needs numbers above zero, and a base that is not 1",
       "m_pow": "math.pow can get too big, or have no answer for these numbers"}

SYS_C = r'''#include <math.h>
#include <stdint.h>
#include <time.h>
double ulf_sys_sin(double x) { return sin(x); }
double ulf_sys_cos(double x) { return cos(x); }
double ulf_sys_tan(double x) { return tan(x); }
double ulf_sys_atan(double x) { return atan(x); }
double ulf_sys_exp(double x) { return exp(x); }
double ulf_sys_log(double x) { return log(x); }
double ulf_sys_log2(double x) { return log2(x); }
double ulf_sys_log10(double x) { return log10(x); }
double ulf_sys_pow(double x, double y) { return pow(x, y); }
static double ulf_seconds(clockid_t c) { struct timespec t; clock_gettime(c, &t); return (double)t.tv_sec + (double)t.tv_nsec / 1e9; }
double ulf_sys_now(void) { return ulf_seconds(CLOCK_REALTIME); }
double ulf_sys_tick(void) { return ulf_seconds(CLOCK_MONOTONIC); }
'''


def sys_c(): return SYS_C


def _runtime():
    one = ("sin", "cos", "tan", "atan", "exp", "log", "log2", "log10")
    out = ["\nextern service UlfSys {"]
    out += [f'    fn {n}(x: f64) -> f64 = "ulf_sys_{n}"' for n in one]
    out += ['    fn pow(x: f64, y: f64) -> f64 = "ulf_sys_pow"', '    fn now() -> f64 = "ulf_sys_now"', '    fn tick() -> f64 = "ulf_sys_tick"', "}"]

    def fn(name, args, body):
        sig = "".join(f"{a}: f64, " for a in args)
        out.append(f"fn ulf_in_{name}({sig}u: i64, line: i64, mut f: UlfIn) -> f64 needs {{ std.sys.Stdio, UlfSys }} {{\n{body}\n}}")

    def bad(cond, kind, text, name):
        return f'    if {cond} {{ ulf_raise(line, K(python.{kind}), "{text}", "{WHY[name]}") }}\n'

    for n in ("sin", "cos", "tan"):
        fn("m_" + n, "x", bad("std.f64.is_infinite(x)", "ValueError", "math domain error", "m_" + n) + f"    UlfSys.{n}(x)")
    fn("m_atan", "x", "    UlfSys.atan(x)")
    for n in ("log", "log2", "log10"):
        fn("m_" + n, "x", bad("x <= 0.0f64", "ValueError", "math domain error", "m_" + n) + f"    UlfSys.{n}(x)")
    fn("m_logb", "xy", bad("x <= 0.0f64 || y <= 0.0f64", "ValueError", "math domain error", "m_logb") +
       "    let top: f64 = UlfSys.log(x)\n    let under: f64 = UlfSys.log(y)\n" +
       '    if under == 0.0f64 { ulf_stop(line, "math.log with base 1 divides by zero") }\n    top / under')
    fn("m_exp", "x", "    let r: f64 = UlfSys.exp(x)\n" +
       '    if std.f64.is_infinite(r) && !std.f64.is_infinite(x) { ulf_stop(line, "math.exp got too big") }\n    r')
    fn("m_pow", "xy", bad("(x == 0.0f64 && y < 0.0f64) || (x < 0.0f64 && std.f64.is_finite(x) && std.f64.is_finite(y) && std.f64.floor(y) != y)",
                          "ValueError", "math domain error", "m_pow") +
       "    let r: f64 = UlfSys.pow(x, y)\n" +
       '    if std.f64.is_infinite(r) && std.f64.is_finite(x) && std.f64.is_finite(y) { ulf_stop(line, "math.pow got too big") }\n    r')
    fn("now", "", "    UlfSys.now()")
    fn("tick", "", "    UlfSys.tick()")
    return "\n".join(out) + "\n"


BLOOD_SYS = _runtime()

# ---- small pure functions, written in Blood. name: the code
PURE = {
    "gcd": """fn ulf_py_gcd(a: i64, b: i64) -> i64 {
    let x: i64 = a
    let y: i64 = b
    if x < 0i64 { x = 0i64 - x }
    if y < 0i64 { y = 0i64 - y }
    while y != 0i64 { let t: i64 = x % y
        x = y
        y = t }
    x
}""",
    "factorial": """fn ulf_py_factorial(n: i64) -> i64 {
    assert n >= 0i64 && n <= 20i64
    let r: i64 = 1i64
    let i: i64 = 2i64
    while i <= n { r = r * i
        i = i + 1i64 }
    r
}""",
    "isqrt": """fn ulf_py_isqrt(n: i64) -> i64 {
    assert n >= 0i64
    let r: i64 = std.f64.sqrt(n.to_f64()).to_i64()
    while r > 3037000499i64 || r * r > n { r = r - 1i64 }
    while r < 3037000499i64 && (r + 1i64) * (r + 1i64) <= n { r = r + 1i64 }
    r
}""",
}
HASHES = ("md5", "sha1", "sha256")
for _h in HASHES:
    PURE[_h] = f"""fn ulf_py_{_h}(s: str) -> str {{
    let bytes: Vec<u8> = std.bytes.of_str(s)
    let raw = std.crypto.{_h}(bytes.view_of())
    let out: str = ""
    let i: u64 = 0u64
    while i < raw.len() {{
        let b: u64 = raw[i].to_u64()
        out.push(ulf_py_nibble(b >> 4u64))
        out.push(ulf_py_nibble(b & 15u64))
        i = i + 1u64
    }}
    out
}}"""
NIBBLE = """fn ulf_py_nibble(n: u64) -> str {
    let digits: str = "0123456789abcdef"
    digits[n..n + 1u64].clone()
}"""


def pure_code(used):
    if not used:
        return ""
    return "\n".join([NIBBLE] * any(u in HASHES for u in used) + [PURE[u] for u in sorted(used)]) + "\n"
