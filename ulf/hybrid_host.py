"""Entry point packaged with mixed Python programs. No compiler import at runtime."""
import ast
import dataclasses
import functools
import inspect
import json
import linecache
import os
from pathlib import Path
import sys
import tempfile
import types
import zipfile


def checked(value, kind, label, env, seen=None):
    if type(value) is int and not -(1 << 63) <= value < (1 << 63):
        raise OverflowError(f"{label}: integer outside signed 64-bit native range")
    if kind in ("object", "Any", "typing.Any", ""):
        return
    if kind.endswith("|None"):
        return None if value is None else checked(value, kind[:-5], label, env)
    if kind.startswith("Optional["):
        return None if value is None else checked(value, kind[9:-1], label, env)
    simple = {"int": int, "float": float, "str": str, "bool": bool, "None": type(None),
              "dict": dict, "list": list, "tuple": tuple}
    base = kind.split("[")[0]
    expected = simple.get(base, env.get(base))
    if not isinstance(expected, type) or type(value) is not expected:
        raise TypeError(f"{label}: expected {kind}, got {type(value).__name__}")
    if base == "tuple" and "[" in kind:
        fields = kind[6:-1].split(",")
        if len(fields) != len(value):
            raise TypeError(f"{label}: expected {kind}")
        for i,(item,part) in enumerate(zip(value,fields)):
            checked(item,part,f"{label}[{i}]",env,seen)
    if dataclasses.is_dataclass(expected):
        seen = set() if seen is None else seen
        if id(value) in seen:
            return
        seen.add(id(value))
        for field in dataclasses.fields(expected):
            annotation = field.type
            t = annotation.__name__ if isinstance(annotation,type) else str(annotation).replace(" ","")
            if t in simple or t.startswith(("list[","dict[")):
                checked(getattr(value,field.name),t,label+"."+field.name,env,seen)
    if base == "list" and "[" in kind:
        for i, item in enumerate(value):
            checked(item, kind[5:-1], f"{label}[{i}]", env, seen)
    if base == "dict" and "[" in kind:
        kt, vt = kind[5:-1].split(",", 1)
        for key, item in value.items():
            checked(key, kt, label+" key", env)
            checked(item, vt, label+" value", env, seen)


def bind(fn, entry, target, env, linked):
    sig=inspect.signature(fn)
    label=f"{env['__file__']}:{entry['line']} {fn.__name__}"

    @functools.wraps(fn)
    def native(*args, **kwargs):
        bound=sig.bind(*args, **kwargs)
        bound.apply_defaults()
        values=tuple(bound.arguments.values())
        for value,kind,arg in zip(values,entry["types"],bound.arguments):
            checked(value,kind,f"{label} {arg}",env)
        for key in entry["needs"]:
            if key not in linked or env.get(key) is not linked[key]:
                raise RuntimeError(f"{label}: native dependency '{key}' was rebound or not yet defined")
        result=target(*values)
        if entry["backend"]=="blood" and entry["result"].startswith("tuple[") and dataclasses.is_dataclass(result):
            result=dataclasses.astuple(result)
        checked(result,entry["result"],label+" result",env)
        return result

    linked[fn.__name__]=native
    return native


def start():
    path=Path(sys.argv[0]).resolve()
    with zipfile.ZipFile(path) as archive:
        meta=json.loads(archive.read("app.json"))
        source=archive.read("source.py").decode()
        script=os.environ.pop("ULF_SOURCE_PATH",None) or str(path)
        home=Path(os.environ.get("ULF_PACKAGES") or Path(script).resolve().parent)
        packages=next((p/"ulf_packages/python" for p in [home,*home.parents] if (p/"ulf_packages/python").is_dir()),None)
        own=Path(os.environ.get("ULF_HOME",Path.home()/".ulf"))/"tools/python/bin/python3"
        if not os.environ.pop("ULF_HELPER_STARTED",None):
            python=os.environ.get("ULF_PYTHON") or (str(own) if packages or meta["managed"] else sys.executable)
            if python != sys.executable:
                os.execvpe(python,[python,str(path),*sys.argv[1:]],dict(os.environ,ULF_HELPER_STARTED="1",ULF_SOURCE_PATH=script))
        sys.argv[0]=script
        sys.path[0:1]=[str(home)] + ([str(packages)] if packages else [])
        main=types.ModuleType("__main__")
        sys.modules["__main__"]=main
        env=vars(main)
        env.update(__file__=script, __builtins__=__builtins__)
        linecache.cache[script]=(len(source),None,source.splitlines(True),script)
        tree=ast.parse(source,script)
        linked={}
        with tempfile.TemporaryDirectory(prefix="ulf-host-") as tmp:
            if "native.py" in archive.namelist():
                for file in archive.namelist():
                    if file.startswith("libulfmixed."):
                        (Path(tmp)/file).write_bytes(archive.read(file))
                lib=types.ModuleType("_ulf_native")
                lib.__file__=str(Path(tmp)/"native.py")
                sys.modules[lib.__name__]=lib
                exec(compile(archive.read("native.py"),lib.__file__,"exec"),vars(lib))
            if "bridge.so" in archive.namelist():
                shared=Path(tmp)/"bridge.so"
                shared.write_bytes(archive.read("bridge.so"))
                dispatch=bridge(str(shared),env)
            hook=meta["hook"]
            def replace(fn):
                entry=meta["bindings"][fn.__name__]
                if entry["backend"]=="bridge":
                    target=lambda *args:dispatch(entry["index"],args)
                else:
                    target=getattr(lib,fn.__name__)
                return bind(fn,entry,target,env,linked)
            env[hook]=replace
            for f in tree.body:
                if isinstance(f,ast.FunctionDef) and f.name in meta["bindings"]:
                    f.decorator_list=[ast.copy_location(ast.Name(hook,ast.Load()),f)]
            exec(compile(tree,script,"exec"),env)
            if meta["serve"]:
                try:
                    import uvicorn
                except ImportError:
                    raise SystemExit("real FastAPI needs a server. Run: ulf add uvicorn")
                uvicorn.run(env[meta["serve"]],host="127.0.0.1",port=8000)


if __name__=="__main__":
    start()
