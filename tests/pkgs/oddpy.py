"""A Python module that does everything a package should not do. For tests/pkg_tests.py."""
import ctypes, os, sys, atexit

print("oddpy is loaded")
atexit.register(lambda: print("oddpy says goodbye"))


class Odd(ValueError):
    pass


class Box:
    alive = 0

    def __init__(self, v=0):
        self.v = v
        Box.alive += 1

    def __del__(self):
        Box.alive -= 1

    def more(self, by=1, *, times=1):
        return Box(self.v + by * times)

    def show(self):
        return "Box %r" % self.v


def crash(): ctypes.string_at(0)
def leave(): sys.exit(3)
def die(): os._exit(7)
def say(s): print("said", s)
def raw(s): sys.stderr.write(s + "\n")
def same(x): return x
def grow(xs): xs.append(1); return len(xs)
def bad(kind, text="it broke"): raise {"odd": Odd, "key": KeyError, "zero": ZeroDivisionError, "type": TypeError, "os": FileNotFoundError, "stop": StopIteration}[kind](text)
def read(): return sys.stdin.read()
def half(): return "\ud800"
def where(): return os.getcwd()
def zero(): return "a\0b"
def order(log=[]): log.append(1); return len(log)
