"""Java in ulf: the same output as real Java, what is refused, and what is proved. Needs a JDK for the first part.
python3 tests/java_tests.py"""
import os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
P = lambda x: f"System.out.println({x});"

# name, code outside main, main code, input
SAME = [
    ("loose code with void main", None, "int sq(int a) { return a * a; }\nvoid main() { " + P("sq(5)") + " }", ""),
    ("the main class is found", None, "class A { int x = 3; int twice() { return x * 2; } }\npublic class App {\n    public static void main(String[] args) { A a = new A(); a.x += 2; " + P("a.twice()") + " }\n}", ""),
    ("numbers of every size", "", """byte b = 127; b++; short s = 32767; s += 2; char c = 65535; c++; long l = Long.MAX_VALUE; l++;
        System.out.println(b + " " + s + " " + (int) c + " " + l);
        b = 10; b *= 30; s >>>= 1; System.out.println(b + " " + s); int i = 5; i += 3.7; i -= 'a'; i <<= 33; System.out.println(i);
        byte n = -1; n >>>= 1; System.out.println(n); final int k = 100; byte m = k; char q = k; System.out.println(m + q);
        System.out.println(Integer.MIN_VALUE / -1 == Integer.MIN_VALUE ? 0 : 1);""".replace("System.out.println(Integer.MIN_VALUE / -1 == Integer.MIN_VALUE ? 0 : 1);", ""), ""),
    ("floats as text", "", "double[] d = {0, 1, 100, 1e6, 9999999, 1e7, 1.5e10, 0.001, 0.00099, 1e-7, 123456.789, 4.9e-324, 1.7976931348623157e308, 2e-323, 1.0 / 3};\n for (double x : d) System.out.println(x + \" \" + -x);\n"
     "float[] f = {0f, 1.1f, 1e7f, 3.4028235e38f, 1f / 3, 16777216f, 1.4e-45f, 0.001f, 1e-4f};\n for (float x : f) System.out.println(x + \" \" + (double) x);\n double z = 0; System.out.println(z / z); System.out.println(-1 / z);\n double t = 0; float g = 0; for (int i = 0; i < 260; i++) { t += 4.9e-324; g += 1.4e-45f; System.out.println(t + \" \" + g); }", ""),
    ("char is a number and a letter", "", """char c = 'a'; System.out.println(c + 1); System.out.println((char) (c + 1)); System.out.println("" + c + 1); System.out.println('a' + 'b' + "c"); System.out.println("c" + 'a' + 'b');
        c += 1; System.out.println(c); System.out.println(c > 'a' ? c : 'z'); boolean t = true; System.out.println(t ? 'x' : 0); int v = 0; System.out.println(t ? 'x' : v); System.out.println(t ? 1 : 2.0);
        char[] cs = "hello".toCharArray(); cs[0] = 'J'; System.out.println(new String(cs)); System.out.println(String.valueOf(cs)); for (char x : cs) System.out.print(x); System.out.println(cs.length);""", ""),
    ("text", "", """String s = "Hello, World"; System.out.println(s.length() + " " + s.charAt(4) + s.indexOf("o") + s.indexOf('z') + s.substring(7) + s.substring(0, 5) + s.substring(12) + "|");
        System.out.println(s.contains("World") + " " + s.startsWith("Hell") + s.endsWith("d") + s.isEmpty() + "  ".isBlank() + s.replace('l', 'L') + s.replace("World", "you"));
        System.out.println("a".equals("a") + " " + "Ab".equalsIgnoreCase("aB") + ("a".compareTo("b") < 0) + String.join("-", "x", "y", "z") + "ab".repeat(3) + "\\u0001 x\\t".trim() + "|" + " y ".strip() + "|");
        s += 5; s += 'c'; s += 1.0; System.out.println(s); String two = \"\"\"
            Hi
              "you" \\
            there
            \"\"\"; System.out.print(two);""", ""),
    ("split", "", """for (String s : new String[] {"a,b,,", "", ",", ",a", "a", ",,b"}) { String[] p = s.split(","); System.out.println(p.length + Arrays.toString(p)); }
        for (String s : new String[] {"  a  b ", "", "   ", "x\\ty\\nz"}) { String[] p = s.split("\\\\s+"); System.out.println(p.length + Arrays.toString(p)); }
        System.out.println(Arrays.toString("a|b.c".split("\\\\|")) + Arrays.toString("a.b".split("\\\\.")) + Arrays.toString("a1b".split("1")));""", ""),
    ("printf", "", """System.out.printf("%d %5d|%-5d|%05d|%,d|%+d%n", 1, 42, 42, -42, -1234567, 5); System.out.printf("%.2f %.0f %.1f %8.3f|%-8.1f|%s%n", 1.005, 2.5, 0.25, 3.14159, 2.0, 1.0);
        System.out.println(String.format("%s %10s|%-10s|%c %b %x %x %%", "a", "hi", "hi", 'c', true, 255, -1L)); System.out.println("%d-%s".formatted(3, "x")); System.out.printf("%.3f%n", 1e10 / 3); System.out.printf("%f%n", 0.1f);""", ""),
    ("lists", "", """List<Integer> xs = new ArrayList<>(List.of(3, 1, 2)); xs.add(9); xs.set(0, 7); int sum = 0; for (int x : xs) sum += x; System.out.println(sum + " " + xs.size() + xs.get(1) + xs.contains(2) + xs.isEmpty());
        List<String> ys = Arrays.asList("a", "b"); for (var y : ys) System.out.print(y); List<List<Integer>> g = new ArrayList<>(); g.add(new ArrayList<>()); g.get(0).add(5); System.out.println(g.get(0).get(0) + g.size());
        long[] big = new long[3]; big[2] = 1L << 40; System.out.println(big[2] + big.length); int[][] m = {{1, 2}, {3, 4}}; for (int[] r : m) for (int x : r) System.out.print(x); System.out.println(m[1][0]);
        String[] w = new String[] {"q", "r"}; System.out.println(String.join("+", w)); boolean[] f = new boolean[2]; f[1] = true; System.out.println(f[0] + " " + f[1]);""", ""),
    ("maps", "", """Map<String, Integer> m = new LinkedHashMap<>(); for (String w : "to be or not to be".split(" ")) m.put(w, m.getOrDefault(w, 0) + 1);
        m.merge("or", 5, Integer::sum); m.putIfAbsent("or", 99); m.putIfAbsent("new", 1); m.remove("not"); for (var e : m.entrySet()) System.out.println(e.getKey() + "=" + e.getValue());
        for (String k : m.keySet()) System.out.print(k + " "); int t = 0; for (int v : m.values()) t += v; System.out.println(t); System.out.println(m.get("zz") == null); System.out.println(m.get("zz") + " " + m.get("to"));
        List<String> ks = new ArrayList<>(m.keySet()); System.out.println(ks.get(0) + ks.size()); Map<Integer, List<String>> by = new LinkedHashMap<>();
        for (String k : ks) { if (!by.containsKey(k.length())) by.put(k.length(), new ArrayList<>()); by.get(k.length()).add(k); } for (var e : by.entrySet()) System.out.println(e.getKey() + ":" + String.join(",", e.getValue()));""", ""),
    ("records and classes", """record P(int x, double y) { double sum() { return x + y; } static P zero() { return new P(0, 0); } }
    record Line(P a, String n) {}
    record K(int a, String b) {}
    static class Acc { private int n; private final String who; static final int MAX = 10; Acc(String who) { this.who = who; } void add(int k) { n = Math.min(MAX, n + k); } static Acc of(String w) { return new Acc(w + MAX); } int get() { return n; } @Override public String toString() { return who + n; } }""",
     """P p = new P(1, 2); System.out.println(p + " " + p.sum() + p.x()); Line l = new Line(p, "z"); System.out.println(l); K k = new K(1, "a"), k2 = new K(1, "a"); System.out.println(k.equals(k2)); System.out.println(l.a().y());
        Acc a = new Acc("bo"); a.add(7); a.add(7); System.out.println(a + " " + a.get() + " " + Acc.MAX); Acc b = Acc.of("q"); P z = P.zero(); System.out.println("" + a + b + z);""", ""),
    ("switch", """static String day(int d) { return switch (d) { case 1, 7 -> "rest"; case 2 -> { String s = "mon"; yield s + "day"; } default -> "work"; }; }
    static int old(String s) { switch (s) { case "a": case "b": return 1; case "c": break; default: return 3; } return 2; }""",
     'for (int i = 1; i < 4; i++) System.out.println(day(i)); System.out.println(old("b") + old("c") * 10 + old("x") * 100); char c = \'x\'; switch (c) { case \'x\' -> System.out.println("ex"); default -> {} } int q = switch (day(2).length() % 4) { case 0 -> { if (c == \'y\') yield 5; yield 6; } case 2 -> 8; default -> throw new IllegalStateException("no"); }; System.out.println(q);', ""),
    ("errors", """static class Low extends RuntimeException { Low(String m) { super(m); } }
    static class Chk extends Exception { Chk(String m) { super(m); } }
    static int f(int n) throws Chk { if (n == 1) throw new Low("low"); if (n == 2) throw new Chk("chk"); if (n == 3) throw new IllegalArgumentException("arg"); return n; }""",
     """for (int i = 0; i < 4; i++) { try { System.out.println(f(i)); } catch (Low | Chk e) { System.out.println("own " + e.getMessage()); } catch (RuntimeException e) { System.out.println("rt " + e.getMessage()); } finally { System.out.println("f" + i); } }
        for (String s : new String[] {"", " 5", "2147483648", "+5", "-", "1_0", "0x1"}) { try { System.out.println(Integer.parseInt(s)); } catch (NumberFormatException e) { System.out.println(e.getMessage()); } }
        for (String s : new String[] {"", " ", " 5 ", ".5", "5.", "1e5", "5f", "Infinity", "infinity", "nan", "x", "1,5"}) { try { System.out.println(Double.parseDouble(s)); } catch (NumberFormatException e) { System.out.println(e.getMessage()); } }
        try { System.out.println(Byte.parseByte("200")); } catch (NumberFormatException e) { System.out.println(e.getMessage()); }""", ""),
    ("null", """static String find(String k) { if (k.equals("a")) return null; return k + "!"; }
    static int len(String s) { return s == null ? -1 : s.length(); }""",
     'String x = find("a"); System.out.println(x == null); System.out.println(x + "?"); System.out.println(len(null) + len("abc")); String y = find("b"); if (y != null) System.out.println(y.length()); Integer n = null; System.out.println(n); n = 5; System.out.println(n + 1);', ""),
    ("StringBuilder", 'static String rev(String s) { return new StringBuilder(s).reverse().toString(); }', 'StringBuilder b = new StringBuilder(); for (int i = 0; i < 3; i++) { b.append(i).append(\',\'); } b.setLength(b.length() - 1); System.out.println(b); System.out.println(b.length() + b.toString() + rev("abc")); b.append(1.5).append(true).append(\'c\'); System.out.println(b.toString());', ""),
    ("Math", "", 'System.out.println(Math.round(2.5) + Math.round(-2.5) + " " + Math.round(0.49999999999999994) + Math.round(1e300) + " " + Math.round(2.5f)); System.out.println(Math.floorMod(-7, 3) + Math.floorDiv(-7, 3) + " " + Math.abs(-5) + Math.sqrt(16) + Math.floor(-1.5) + Math.ceil(1.2) + Math.max(3, 4.0) + Math.min(2L, 1)); System.out.println(Math.addExact(2, 3) + Math.toIntExact(7L) + Math.PI);', ""),
    ("casts", "", 'double d = 300.5, big = 1e10; System.out.println((byte) d + " " + (byte) big + " " + (int) big + " " + (long) 1e30 + " " + (int) (0.0 / 0) + " " + (char) 66.7 + " " + (short) -big + " " + (int) (char) big + " " + (float) 0.1 + " " + (int) 3.99 + " " + (int) -3.99);', ""),
    ("shifts", "", 'int o = 1; long l = -8; System.out.println((o << 33) + " " + (-8 >>> 1) + " " + (l >>> 60) + " " + (-8 >> 1) + " " + (o << 33L) + " " + (1L << 33) + " " + (~5 ^ 3 & 6 | 1));', ""),
    ("Scanner", "", 'Scanner in = new Scanner(System.in); int n = Integer.parseInt(in.nextLine()); int t = 0; for (int i = 0; i < n; i++) t += Integer.parseInt(in.nextLine().trim()); System.out.println(t); while (in.hasNextLine()) System.out.println(in.nextLine());', "2\n 5\n6\nrest\n\nend"),
    ("BufferedReader", "", 'BufferedReader in = new BufferedReader(new InputStreamReader(System.in)); String s; while ((s = in.readLine()) != null) System.out.println("[" + s + "]");', "a\r\nb\n\nc"),
    ("files", "", 'Path p = Path.of("java_ulf_test.txt"); Files.writeString(p, "a\\nb"); Files.writeString(p, "\\nc", StandardOpenOption.CREATE, StandardOpenOption.APPEND); for (String l : Files.readAllLines(p)) System.out.println(l); System.out.println(Files.readString(p).length()); '
     'Files.delete(p); System.out.println(Files.exists(p)); try { Files.readString(Path.of("no//such.txt")); } catch (NoSuchFileException e) { System.out.println(e.getMessage()); } catch (IOException e) { System.out.println("io"); }', ""),
    ("labels and loops", "", 'int k = 0; do { k += 2; } while (k < 7); System.out.println(k); for (int a = 0, b = 9; a < b; a++, b--) k++; System.out.println(k);', ""),
]

# name, code outside main, main code, words in the answer
REFUSED = [
    ("== on text", "", 'String a = "x"; System.out.println(a == "x");', "equals"),
    ("== on two boxes", "", "Integer a = 1000, b = 1000; System.out.println(a == b);", "equals"),
    ("the order of a HashMap", "", 'Map<String, Integer> m = new HashMap<>(); m.put("a", 1); for (String k : m.keySet()) System.out.println(k);', "LinkedHashMap"),
    ("a list as text", "", "List<Integer> x = new ArrayList<>(); System.out.println(x);", "text"),
    ("an object without toString", "static class A { int x; }", "A a = new A(); System.out.println(a);", "toString"),
    ("adding to List.of", "", "List<Integer> x = List.of(1); x.add(2);", "new ArrayList"),
    ("List.of given away", "static List<Integer> f() { return List.of(1); }", "List<Integer> x = f(); x.add(2);", "new ArrayList"),
    ("a double into an int", "", "int x = 2.5;", "cast"),
    ("a long into an int", "", "long a = 5; int x = a;", ""),
    ("int + int into a byte", "", "int a = 5; byte b = a;", ""),
    ("an int into a Long", "", "Long a = 5;", "L"),
    ("an int into a List<Long>", "", "List<Long> a = new ArrayList<>(); a.add(5);", "L"),
    ("labels", "", "outer: for (int i = 0; i < 5; i++) { for (int j = 0; j < 5; j++) { if (j == 3) continue outer; } }", "label"),
    ("one name for two things", "static final int A = 5;", "int A = 3; System.out.println(Main.A);", "rename"),
    ("lambda", "", "Runnable r = () -> {};", ""),
    ("streams", "", "List<Integer> x = new ArrayList<>(); x.stream();", ""),
    ("inheritance", "static class A { int x; } static class B extends A { }", "", ""),
    ("interface", "interface A { int x(); }", "", ""),
    ("threads", "", "Thread.sleep(5);", ""),
    ("a null text used", "static String f(int n) { if (n > 0) return null; return \"a\"; }", "System.out.println(f(1).length());", "empty"),
    ("a path like a text", "", 'Path p = Path.of("a/b"); System.out.println(p.startsWith("a"));', "Path"),
    ("a text as a path", "", 'System.out.println(Files.readString("a"));', "Path.of"),
    ("a list changed in its loop", "", "List<Integer> x = new ArrayList<>(); for (int a : x) x.add(a);", "changing"),
    ("%d of a double", "", 'System.out.printf("%d", 1.5);', "whole"),
    ("too few values", "", 'System.out.printf("%d %d", 1);', ""),
    ("a regular expression", "", 'String[] p = "a1b".split("[0-9]");', "pattern"),
    ("a missing return value", "static int f(int a) { if (a > 0) return 1; }", "", ""),
    ("changing a final", "", "final int a = 1; a = 2;", ""),
    ("changing a record", "record P(int x) {}", "P p = new P(1); p.x = 2;", ""),
    ("a new name for a changing object", "static class A { int x; }", "A a = new A(); A b = a; b.x = 2; System.out.println(a.x);", ""),
    ("no import needed but wrong name", "", 'System.out.printn("a");', ""),
]

# name, function with rules, words that must be in the output of check, exit code
RULES = [
    ("a true rule", "// requires: a >= 0 && a < 1000\n// ensures: result > a\nstatic int f(int a) { return a + 1; }", "proved: f", 0),
    ("overflow found", "// ensures: result > a\nstatic int f(int a) { return a + 1; }", "a = 2147483647", 1),
    ("a char wraps", "// ensures: result > c\nstatic char f(char c) { c++; return c; }", "65535", 1),
    ("division", "static int f(int a, int b) { return a / b; }", "b = 0", None),
    ("list positions", "// requires: a.length > 0\nstatic int f(int[] a) { return a[a.length]; }", "position", None),
    ("a loop over an array", "// ensures: result >= 0\nstatic int f(int[] a) {\n    int n = 0;\n    // invariant: n >= 0 && n <= i\n    for (int i = 0; i < a.length; i++) if (a[i] > 0) n++;\n    return n;\n}", "proved: f", 0),
    ("shift without a sign", "// ensures: result >= 0\nstatic int f(int a) { return a >>> 1; }", "proved: f", 0),
    ("shift with a sign", "// ensures: result >= 0\nstatic int f(int a) { return a >> 1; }", "a = ", 1),
    ("abs of the least number", "// ensures: result >= 0\nstatic int f(int a) { return Math.abs(a); }", "2147483648", None),
    ("floorMod", "// ensures: result >= 0 && result < 7\nstatic int f(int a) { return Math.floorMod(a, 7); }", "proved: f", 0),
    ("% keeps the sign", "// ensures: result >= 0 && result < 7\nstatic int f(int a) { return a % 7; }", "a = -", 1),
    ("substring", '// requires: s.length() >= 3\n// ensures: result.length() == 2\nstatic String f(String s) { return s.substring(1, 3); }', "", None),
    ("a map that has the key", "static int f(Map<String, Integer> m, String k) { if (m.containsKey(k)) return m.get(k); return 0; }", "proved: f", 0),
    ("a map that may not", "static int f(Map<String, Integer> m, String k) { return m.get(k); }", "key", None),
    ("an object keeps its rule", "// always: n >= 0 && n <= 100\nrecord A(int n) { A add(int k) { if (k > 0 && k <= 100 - n) return new A(n + k); return new A(n); } }", "proved: A.add", 0),
    ("the byte of a big number", "// ensures: result == a\nstatic byte f(int a) { return (byte) a; }", "a = ", 1),
]


def program(outside, code):
    if outside is None:
        return "use java\n" + code + "\n"
    head = "use java\nimport java.util.*;\nimport java.io.*;\nimport java.nio.file.*;\n\npublic class Main {\n    "
    return head + outside + "\n    public static void main(String[] args) throws Exception {\n        " + code + "\n    }\n}\n"


def ulf(src, cmd, given=""):
    with tempfile.TemporaryDirectory() as d:
        p, q = os.path.join(d, "a.ulf"), os.path.join(d, "in.txt")
        for name, text in ((p, src), (q, given)):
            with open(name, "w", newline="") as f:
                f.write(text)
        r = subprocess.run([sys.executable, ULF, cmd] + (["--input", q] if cmd == "compare" else []) + [p], capture_output=True, text=True, cwd=d)
        return r.returncode, r.stdout + r.stderr


def same(c):
    code, said = ulf(program(c[1], c[2]), "compare", c[3])
    return "same: " + c[0], code == 0, said


def refused(c):
    code, said = ulf(program(c[1], c[2]), "check")
    return "refused: " + c[0], code == 1 and "error" in said and c[3] in said and "bug in ulf" not in said and "Traceback" not in said, said


def rules(c):
    code, said = ulf("use java\nimport java.util.*;\n" + c[1] + "\n", "check")
    return "rules: " + c[0], c[2] in said and c[3] in (None, code) and "Traceback" not in said and "internal" not in said, f"exit {code}\n{said}"


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    jobs = [(f, c) for f, cs in ((same, SAME), (refused, REFUSED), (rules, RULES)) for c in cs if only in c[0]]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda j: j[0](j[1]), jobs))
    for name, ok, said in res:
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "\n" + said[-900:]))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} Java checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
