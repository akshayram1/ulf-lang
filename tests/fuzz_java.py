"""Random Java programs: ulf must print exactly what real Java prints. Needs a JDK.
python3 tests/fuzz_java.py [seed] [programs]"""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
WHOLE = ("byte", "short", "char", "int", "long")
NUM = WHOLE + ("float", "double")
BOX = {"int": "Integer", "long": "Long", "double": "Double", "char": "Character", "String": "String", "byte": "Byte", "short": "Short", "boolean": "Boolean"}
WIDE = {"byte": ("byte",), "short": ("byte", "short"), "char": ("char",), "int": ("byte", "short", "char", "int"), "long": ("byte", "short", "char", "int", "long"),
        "float": NUM[:6], "double": NUM}
BIG = {"int": ["0", "1", "-1", "7", "255", "65536", "2147483647", "-2147483648", "0xFF00FF00", "1_000_003"], "long": ["0L", "1L", "-5L", "4294967296L", "9223372036854775807L", "-9223372036854775808L"],
       "float": ["0.5f", "1.1f", "-3.25f", "1e10f", "16777217f", "0f"], "double": ["0.1", "2.5", "-0.5", "1e300", "1e-7", "123456789.125", "0.0", "1e7", "3d"],
       "char": ["'a'", "'Z'", "'0'", "' '"], "byte": ["(byte) 200", "(byte) 5"], "short": ["(short) 40000", "(short) -3"]}
TEXTS = ['""', '"a"', '"abc"', '"a,b,,c,,"', '"  x y  "', '"Hello World"', '"\\t12 "', '"42"', '"-7"', '"3.50"', '"z\\u00e9z"', '"\\ud83d\\ude00!"', '"a|b|"', '"tail "']


class Make:
    def __init__(self, r): self.r, self.n, self.vars, self.out, self.ind = r, 0, {}, [], 2

    def var(self, ty):
        have = [v for v, t in self.vars.items() if t == ty]
        return self.r.choice(have) if have else None

    # ---- values

    def num(self, ty, depth=2):
        """A value that Java gives this type, or a smaller one that widens to it."""
        r, k = self.r, self.r.random()
        if depth <= 0 or k < 0.2:
            return (self.var(ty) if r.random() < 0.6 else None) or f"({r.choice(BIG[ty])})"
        if k < 0.3:
            return f"(({ty}) {self.num(r.choice(NUM), depth - 1)})"
        if k < 0.36:
            return f"({self.test(depth - 1)} ? {self.num(ty, depth - 1)} : {self.num(ty, depth - 1)})"
        if ty in ("byte", "short", "char"):
            return f"(({ty}) ({self.num(r.choice(('int', 'long', 'double')), depth - 1)}))"
        small = lambda: self.num(r.choice(WIDE[ty]), depth - 1)
        if ty in ("float", "double"):
            if k < 0.45 and ty == "double":
                return f"Math.{r.choice(['sqrt', 'floor', 'ceil', 'abs'])}({self.num('double', depth - 1)})"
            if k < 0.5:
                return f"Math.{r.choice(['min', 'max'])}({self.num(ty, depth - 1)}, {small()})"
            return f"({self.num(ty, depth - 1)} {r.choice('+-*/%')} {small()})"
        if k < 0.42:
            return f"({self.num(ty, depth - 1)} {r.choice(['<<', '>>', '>>>'])} {self.num(r.choice(('int', 'long', 'byte')), depth - 1)})"
        if k < 0.5:
            return f"({self.num(ty, depth - 1)} {r.choice('/%')} {self.num('int', 0)[:0]}{r.choice(['3', '7', '1000', '((' + self.num('int', 0) + ' & 7) + 1)'])})"
        if k < 0.56:
            return f"Math.{r.choice(['min', 'max'])}({self.num(ty, depth - 1)}, {small()})"
        if k < 0.6 and ty == "int":
            return f"Math.floorMod({self.num('int', depth - 1)}, {r.choice(['5', '-4', '97'])})"
        if k < 0.65:
            return f"Math.round({self.num('double' if ty == 'long' else 'float', depth - 1)})"
        if k < 0.7:
            return f"({r.choice(['-', '~', '+'])}{self.num(ty, depth - 1)})"
        if k < 0.76 and ty == "int":
            return r.choice([f"{self.text(1)}.length()", f"{self.text(1)}.indexOf({self.text(0)})", f"{self.text(1)}.indexOf('a')"])
        return f"({self.num(ty, depth - 1)} {r.choice(['+', '-', '*', '&', '|', '^'])} {small()})"

    def test(self, depth=1):
        r, k = self.r, self.r.random()
        if depth <= 0 or k < 0.1:
            return self.var("boolean") or r.choice(["true", "false"])
        if k < 0.2:
            return f"({self.test(depth - 1)} {r.choice(['&&', '||', '==', '!='])} {self.test(depth - 1)})"
        if k < 0.25:
            return f"!{self.test(depth - 1)}"
        if k < 0.45:
            return r.choice([f"{self.text(0)}.equals({self.text(0)})", f"{self.text(0)}.contains({self.text(0)})", f"{self.text(0)}.startsWith({self.text(0)})", f"{self.text(0)}.isEmpty()",
                             f"{self.text(0)}.isBlank()", f"({self.text(0)}.compareTo({self.text(0)}) {r.choice(['<', '>=', '=='])} 0)"])
        return f"({self.num(r.choice(NUM), depth - 1)} {r.choice(['<', '<=', '>', '>=', '==', '!='])} {self.num(r.choice(NUM), depth - 1)})"

    def text(self, depth=1):
        r, k = self.r, self.r.random()
        if depth <= 0 or k < 0.3:
            return (self.var("String") if r.random() < 0.5 else None) or r.choice(TEXTS)
        a = self.text(depth - 1)
        if k < 0.5:
            return f"({a} + {self.printable(depth - 1)})"
        if k < 0.6:
            return f"String.valueOf({self.printable(depth - 1)})"
        if k < 0.75:
            return a + r.choice([".trim()", ".strip()", ".repeat(2)", '.replace("a", "<>")', ".replace('b', 'q')", ".substring(0)"])
        return self.format()

    def printable(self, depth=1):
        r = self.r
        ty = r.choice(["int", "long", "double", "float", "byte", "short", "boolean", "String", "char"])
        if ty == "char":  # not half an emoji
            return f"((char) ({self.num('int', depth)} & 127))"
        return self.test(depth) if ty == "boolean" else f"({self.text(depth)})" if ty == "String" else self.num(ty, depth)

    def format(self):
        r, out, vals = self.r, "", []
        for _ in range(r.randint(1, 3)):
            k = r.choice("dfsxcbn%")
            w = str(r.randint(1, 12)) if r.random() < 0.5 else ""
            side = "-" if w and r.random() < 0.4 else ""
            if k in "n%":
                out += "%" + k
                continue
            if k == "d":
                fl = side or r.choice(["", "", ",", "+", "0" if w else "", ",+"])
                out += f"%{fl}{w}d"
                vals.append(self.num(r.choice(["int", "long", "byte", "short"]), 1))
            elif k == "f":
                out += f"%{side}{w}{r.choice(['', '.0', '.1', '.2', '.3', '.10'])}f"
                vals.append(self.num(r.choice(["double", "float"]), 1))
            elif k == "x":
                out += f"%{side or r.choice(['', '0' if w else ''])}{w}x"
                vals.append(self.num(r.choice(["int", "long", "byte", "short"]), 1))
            else:
                out += f"%{side}{w}{k}"
                vals.append(self.printable(1) if k == "s" else self.test(1) if k == "b" else f"(char) ({self.num('int', 1)} & 127)")
            out += r.choice(["", " ", "|", ", "])
        vals = [v if v[0] != "'" else f"({v})" for v in vals]
        return f"String.format({', '.join([chr(34) + out + chr(34)] + vals)})"

    # ---- statements

    def put(self, x): self.out.append("    " * self.ind + x)

    def name(self):
        self.n += 1
        return f"v{self.n}"

    def show(self): self.put(f'System.out.println({" + ".join(["%sL%d %s" % (chr(34), len(self.out), chr(34))] + [self.printable(2) for _ in range(self.r.randint(1, 2))])});')

    def stmt(self, depth=2):
        r, k = self.r, self.r.random()
        if k < 0.3:
            return self.show()
        if k < 0.5:
            ty = r.choice(NUM + ("String", "boolean"))
            v, x = self.name(), None
            x = self.text(2) if ty == "String" else self.test(2) if ty == "boolean" else self.num(ty, 2)
            self.put(f"{r.choice(['', '', 'final ']) if ty in ('int', 'char') else ''}{ty} {v} = {x};")
            if not self.out[-1].strip().startswith("final"):
                self.vars[v] = ty
            else:
                self.put(f'System.out.println("f" + (int) {v} + ({self.test(1)} ? {v} : 7L));')
            return
        if k < 0.62 and self.vars:
            v = r.choice(list(self.vars))
            ty = self.vars[v]
            if ty == "String":
                return self.put(f"{v} += {self.printable(1)};" if r.random() < 0.6 else f"{v} = {self.text(1)};")
            if ty == "boolean":
                return self.put(f"{v} = {self.test(2)};")
            op = r.choice(["+=", "-=", "*=", "++", "--"] + (["&=", "|=", "^=", "<<=", ">>=", ">>>="] if ty in WHOLE else ["/="]))
            return self.put(f"{v}{op};" if op in ("++", "--") else f"{v} {op} {self.num('int' if '<' in op or '>' in op or op[0] in '&|^' else r.choice(NUM), 1)};")
        if depth == 0:
            return self.show()
        if k < 0.72:
            return self.block(f"if ({self.test(2)}) {{", depth, r.random() < 0.5)
        if k < 0.78:
            i = self.name()
            self.put(f"for (int {i} = 0; {i} < {r.randint(1, 4)}; {i}++) {{")
            self.inside(depth)
            return self.put("}")
        if k < 0.82:
            return self.switch(depth)
        if k < 0.88:
            return self.tried(depth)
        return r.choice([self.lists, self.maps, self.split, self.records, self.builder, self.arrays])()

    def inside(self, depth):
        saved = dict(self.vars)
        self.ind += 1
        for _ in range(self.r.randint(1, 3)):
            self.stmt(depth - 1)
        self.ind -= 1
        self.vars = saved

    def block(self, head, depth, more):
        self.put(head)
        self.inside(depth)
        if more:
            self.put("} else {")
            self.inside(depth)
        self.put("}")

    def switch(self, depth):
        r = self.r
        self.put(f"switch (Math.floorMod({self.num('int', 1)}, 5)) {{" if r.random() < 0.7 else f"switch ({self.text(0)}) {{")
        ints = "floorMod" in self.out[-1]
        arrow, labels = r.random() < 0.5, ["0", "1", "2, 3"] if ints else ['"a"', '"abc", "42"', '""']
        self.ind += 1
        for x in r.sample(labels, 2) + ["default"]:
            word = x if x == "default" else f"case {x}"
            self.put(f"{word} -> {{" if arrow else f"{word}: {{")
            self.inside(depth)
            self.put("}" if arrow else "break; }")
        self.ind -= 1
        self.put("}")
        x, v = self.var("int"), self.name()
        if x:
            self.put(f'String {v} = switch ({x}) {{ case 0, 1 -> {self.text(0)}; case 7 -> "seven"; default -> {self.text(0)}; }};')
            self.vars[v] = "String"

    def tried(self, depth):
        r, e = self.r, self.name()
        self.put("try {")
        self.inside(depth)
        self.ind += 1
        t = r.choice(['"12"', '"x"', '""', '" 5"', '"+5"', '"2147483648"', '"-"', '"1e3"', '"0.5"', '"-0"', '"5."', '"1f"', '"NaN"', '"99999999999999999999"', '"7 7"'])
        self.put("System.out.println(" + r.choice([f"Integer.parseInt({t})", f"Long.parseLong({t})", f"Double.parseDouble({t})", f"Byte.parseByte({t})", f"Integer.valueOf({t})", f"boom({self.num('int', 0)})"]) + ");")
        self.ind -= 1
        self.put(f"}} catch ({r.choice(['NumberFormatException', 'IllegalArgumentException', 'NumberFormatException | IllegalStateException', 'RuntimeException', 'Oops'])} {e}) {{")
        self.put(f'    System.out.println("caught " + {e}.getMessage() + ({e} instanceof RuntimeException));')
        self.put(f"}} catch (Exception {e}) {{")
        self.put(f'    System.out.println("other " + {e}.getClass().getSimpleName() + {e}.getMessage());')
        if r.random() < 0.4:
            self.put('} finally {')
            self.put('    System.out.println("last");')
        self.put("}")

    def lists(self):
        r, ty, v, x = self.r, self.r.choice(["int", "long", "String", "char", "byte"]), self.name(), self.name()
        val = lambda: self.text(1) if ty == "String" else f"(({ty}) ({self.num('int', 1)} & 127))"
        self.put(f"List<{BOX[ty]}> {v} = new ArrayList<>();")
        for _ in range(r.randint(1, 5)):
            self.put(f"{v}.add({val()});")
        self.put(f"{v}.set({v}.size() - 1, {val()});")
        self.put(f"for ({r.choice([ty, BOX[ty], 'var'])} {x} : {v}) System.out.print({x} + \" \");")
        self.put(f'System.out.println({v}.size() + " " + {v}.contains({val()}) + {v}.get(0) + {v}.isEmpty());')

    def maps(self):
        r, m, x = self.r, self.name(), self.name()
        self.put(f"Map<String, Integer> {m} = new LinkedHashMap<>();")
        for _ in range(r.randint(2, 7)):
            key = self.r.choice(['"a"', '"b"', '"c"', self.text(1)])
            v = self.name()
            self.put(f"int {v} = {self.num('int', 1)};")
            k2 = self.name()
            self.put(f"String {k2} = {key};")
            self.put(f"{m}." + r.choice([f"put({k2}, {v})", f"merge({k2}, {v}, Integer::sum)", f"remove({k2})", f"putIfAbsent({k2}, {v})", f"put({k2}, {m}.getOrDefault({k2}, 0) + 1)"]) + ";")
        g = self.name()
        self.put(f'Integer {g} = {m}.get("a");')
        self.put(f'System.out.println({m}.size() + " " + {g} + ({g} == null ? -1 : {g} * 2) + {m}.containsKey("b"));')
        self.put(r.choice([f'for (Map.Entry<String, Integer> {x} : {m}.entrySet()) System.out.println({x}.getKey() + "=" + {x}.getValue());', f"for (String {x} : {m}.keySet()) System.out.println({x} + {m}.get({x}));",
                           f"for (int {x} : {m}.values()) System.out.println({x});"]))

    def split(self):
        by = self.r.choice(['","', '"\\\\s+"', '"\\\\|"', '" "', '"a"', '"b,"'])
        v = self.name()
        self.put(f"String[] {v} = ({self.text(1)}).split({by});")
        self.put(f'System.out.println({v}.length + "[" + String.join("][", {v}) + "]");')

    def records(self):
        v, w = self.name(), self.name()
        make = lambda: f"new Rec({self.num('int', 1)}, {self.num('double', 1)}, {self.text(1)}, {self.test(1)}, (char) ({self.num('int', 1)} & 127))"
        self.put(f"Rec {v} = {make()};")
        self.put(f"System.out.println({v});")
        self.put(f"System.out.println({v}.a() + {v}.sum() + {v}.s());")
        self.put(f"Pair {w} = new Pair({v}.a(), {v}.s());")
        self.put(f'System.out.println({w}.equals({w}) + " " + {w});')
        self.put(f"Box {w}b = new Box({self.text(0)});")
        self.put(f"{w}b.grow({self.num('int', 1)});")
        self.put(f"{w}b.grow({self.num('long', 1)} > 3 ? 1 : 2);")
        self.put(f"System.out.println({w}b);")

    def builder(self):
        v = self.name()
        self.put(f"StringBuilder {v} = new StringBuilder({self.r.choice(['', self.text(0)])});")
        for _ in range(self.r.randint(1, 3)):
            self.put(f"{v}.append({self.printable(1)}).append({self.printable(0)});")
        if self.r.random() < 0.5:
            self.put(f"{v}.reverse();")
        self.put(f"System.out.println({v}.length() + {v}.toString());")

    def arrays(self):
        r, v, ty = self.r, self.name(), self.r.choice(NUM)
        self.put(f"{ty}[] {v} = new {ty}[{r.randint(2, 5)}];")
        self.put(f"{v}[1] {r.choice(['', '+', '-', '*'])}= {self.num(ty, 1)};")
        self.put(f"{v}[0]{r.choice(['++', '--'])};")
        self.put(f"double {v}s = 0;")
        self.put(f"for ({ty} x : {v}) {v}s += x;")
        self.put(f'System.out.println({v}s + " " + {v}.length + " " + {"(int) " if ty == "char" else ""}{v}[1]);')

    def program(self):
        fs = ""
        for i in range(3):
            self.out, self.vars = [], {"a": "int", "b": "long", "c": "double", "s": "String"}
            for _ in range(r_size):
                self.stmt()
            fs += f"    static void run{i}(int a, long b, double c, String s) {{\n" + "\n".join(self.out) + "\n    }\n"
        calls = "".join(f"        run{i}({a});\n" for i in range(3) for a in ('3, -4L, 0.1, "x,y"', '-2147483648, 9223372036854775807L, -1e10, ""'))
        return HEAD + fs + "    public static void main(String[] args) {\n" + calls + "    }\n}\n"


r_size = 12
HEAD = """use java
import java.util.*;

public class Main {
    record Rec(int a, double d, String s, boolean ok, char c) {
        double sum() { return a + d; }
    }
    record Pair(int a, String s) {}
    static class Box {
        private String name;
        private int size = 1;
        Box(String name) { this.name = name; }
        void grow(int n) { size += n; name += n; }
        @Override
        public String toString() { return name + "#" + size; }
    }
    static class Oops extends RuntimeException {
        Oops(String m) { super(m); }
    }
    static int boom(int n) {
        if (n > 0) throw new Oops("n" + n);
        if (n < 0) throw new IllegalStateException("minus " + n);
        return n;
    }
"""


def job(seed):
    src = Make(random.Random(seed)).program()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.ulf")
        with open(p, "w") as f:
            f.write(src)
        r = subprocess.run([sys.executable, ULF, "compare", p], capture_output=True, text=True)
    return seed, r.returncode == 0, src, (r.stdout[-1500:] + r.stderr[-1500:])


if __name__ == "__main__":
    first, count = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 20
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(job, range(first, first + count)))
    bad = [r for r in res if not r[1]]
    for seed, _, src, said in bad[:6]:
        keep = os.path.join(tempfile.gettempdir(), f"ulf_java_{seed}.ulf")
        with open(keep, "w") as f:
            f.write(src)
        print(f"PROBLEM seed {seed}: {keep}\n{said}\n")
    print(f"{len(res) - len(bad)} of {len(res)} random programs printed the same as real Java")
    sys.exit(bool(bad))
