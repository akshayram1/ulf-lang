"""Last resort for valid Python rejected by the native frontend.

Keep a single real module namespace. Export closed, side-effect-free functions
through the ordinary checked Blood library ABI. A small C backend can call
back into that namespace with live object references. Only the Blood subset
is ever submitted to Z3.
"""
import ast
import builtins
import io
import json
import os
from pathlib import Path
import re
import subprocess
import symtable
import sys
import tempfile
import tokenize
import zipfile

from . import cli, full_bridge, receipt
from .cache import sha
from .library import Library, EXT, calls
from .netlib import SECRET
from .packages import ready, tool
from .pkglib import command, missing
from .tree import UlfError, CONTRACT, lost_rule, TOUCHES, touch_words


def annotations(f):
    args = f.args.posonlyargs + f.args.args + f.args.kwonlyargs
    return [ast.unparse(a.annotation).replace(" ","") if a.annotation else "" for a in args]


def check_names(code, tree):
    module = symtable.symtable(code, "<ulf>", "exec")
    defined = set(vars(builtins)) | {"__file__", "__cached__", "__builtins__"}
    defined.update(s.get_name() for s in module.get_symbols() if s.is_assigned() or s.is_imported())
    if any(isinstance(n,ast.ImportFrom) and any(a.name=="*" for a in n.names) for n in ast.walk(tree)):
        raise UlfError("cannot check names imported with *; import individual names",1,"name")
    stack = [module]
    while stack:
        table = stack.pop()
        stack.extend(table.get_children())
        for s in table.get_symbols():
            key = s.get_name()
            if s.is_global() and s.is_referenced() and key not in defined:
                line = next((n.lineno for n in ast.walk(tree) if isinstance(n,ast.Name) and n.id==key),table.get_lineno())
                raise UlfError(f"name '{key}' does not exist",line,"name")


def first(f):
    return min([f.lineno]+[d.lineno for d in f.decorator_list])


def rules_in(code, definitions):
    # Tokenize to distinguish a contract from a comment inside a string.
    lines = code.split("\n")
    found = {f:[] for f in definitions}
    for token in tokenize.generate_tokens(io.StringIO(code).readline):
        if token.type != tokenize.COMMENT:
            continue
        at = token.start[0]
        line = lines[at-1]
        if not CONTRACT.match(line) and lost_rule(line):
            raise UlfError(lost_rule(line),at,"contract")
        m=CONTRACT.match(line)
        if not m:
            continue
        owner=next((f for f in definitions if first(f)<=at<=f.end_lineno or
                    at < first(f) and all(not s.strip() or s.lstrip().startswith("#") for s in lines[at:first(f)-1])),None)
        if not owner:
            raise UlfError("a rule requires native code directly below it",at,"contract")
        found[owner].append((at,m[1],m[2]))
    return found


class Plan:
    def __init__(self,src,reason,server=False):
        self.src=src
        header=re.search(r"^use[ \t]+(?:py|python)\s*;?[ \t]*$",src,re.M)
        if not header:
            raise reason
        if any(x.strip() and not x.lstrip().startswith("#") for x in src[:header.start()].splitlines()):
            raise UlfError("calls between other languages and real Python require a native wrapper in a separate file",reason.line or 1,"unsupported")
        self.code=src[:header.start()]+("\n"*src[header.start():header.end()].count("\n"))+src[header.end():]
        for i,line in enumerate(src.split("\n"),1):
            if SECRET.search(line):
                raise UlfError("a secret key cannot be embedded in source. Use an environment variable",i,"secret")
        try:
            tree=ast.parse(self.code)
            compile(tree,"<ulf>","exec")
            check_names(self.code,tree)
        except (SyntaxError,ValueError) as e:
            if re.search(r"^use\s+(js|javascript|c|cs|csharp|java)\b",src,re.M):
                raise UlfError("cannot link a REAL Python section to another language; provide native typed functions",reason.line or 1,"unsupported")
            raise UlfError(getattr(e,"msg",str(e)),getattr(e,"lineno",None) or 1,"syntax")
        self.hook="_ulf_native_bind"
        while self.hook in src:
            self.hook+="_"
        defs=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.ClassDef,ast.AsyncFunctionDef))]
        rules=rules_in(self.code,defs)
        self.entries=[]
        self.bindings={}
        self.bridge=[]
        self.managed = os.environ.get("ULF_PARSER_UPGRADE") == "1"
        self.serve = ""
        if server and not any(isinstance(n,ast.Call) and ast.unparse(n.func) in ("run","uvicorn.run")
                              for n in ast.walk(tree)):
            self.serve = next((n.targets[0].id for n in tree.body if isinstance(n,ast.Assign)
                               and isinstance(n.targets[0],ast.Name) and isinstance(n.value,ast.Call)
                               and ast.unparse(n.value.func) in ("fastapi.FastAPI","FastAPI")), "")
        rejected={}
        self.native={}
        if server and any(rules.values()):
            raise UlfError("a real FastAPI application cannot enforce native rules",next(v[0][0] for v in rules.values() if v),"contract")
        for f in defs:
            why=""
            if server:
                why=reason.msg+"; the whole app must run in real FastAPI"
            elif not isinstance(f,ast.FunctionDef):
                why="Python owns class identity and initialization" if isinstance(f,ast.ClassDef) else "async scheduling requires Python"
            elif f.decorator_list or f.args.vararg or f.args.kwarg or f.args.kwonlyargs or f.args.posonlyargs:
                why="dynamic signature or decorator; use a direct typed function"
            elif sum(other.name==f.name for other in defs)>1:
                why="the definition is replaced during module execution"
            elif any(not t for t in annotations(f)):
                # Only body constraints are independent of the order of dynamic calls.
                from .py_infer import Infer, plain, annotation
                facts = Infer(tree).from_body(f) if plain(f) else {}
                if facts and all(facts.values()):
                    for arg in f.args.args:
                        if arg.arg in facts:
                            arg.annotation = annotation(facts[arg.arg], arg)
                else:
                    why="missing parameter types in a dynamic module; annotate parameters"
            elif any(isinstance(n,(ast.Yield,ast.YieldFrom,ast.Global,ast.Nonlocal,ast.Lambda,ast.AsyncFunctionDef)) or
                     isinstance(n,ast.FunctionDef) and n is not f for n in ast.walk(f)):
                why="generator, nested scope or shared state requires Python"
            elif any(isinstance(n,ast.Constant) and type(n.value) is int and not -(1<<63)<=n.value<(1<<63) for n in ast.walk(f)):
                why="unbounded Python integer"
            if why:
                rejected[f]=why
            else:
                self.native[f.name]=f

        # Shrink to a closed subset, retaining original line numbers. If one
        # definition falls out, recheck every caller and its proof dependencies.
        while self.native:
            lines=[""]*len(src.split("\n"))
            lines[src[:header.start()].count("\n")]="use python"
            for f in self.native.values():
                lines[f.lineno-1:f.end_lineno]=src.split("\n")[f.lineno-1:f.end_lineno]
                for line,_,_ in rules[f]:
                    lines[line-1]=src.split("\n")[line-1]
            projection="\n".join(lines)
            try:
                self.program=cli.typed(projection)
                functions=self.program[0]
                for k,f in self.native.items():
                    if k not in functions:
                        raise UlfError("not a direct function",f.lineno,"unsupported")
                    core=functions[k]
                    if core.reach or core.throws or core.changes:
                        raise UlfError("side effects, exceptions or mutable arguments need live Python objects",f.lineno,"unsupported")
                    # Collection lowering uses private records. Only scalar tuple
                    # returns have a lossless adapter in the helper.
                    if not f.returns and "ulf_collection_" in core.ret:
                        raise UlfError("write the tuple result type at this boundary",f.lineno,"unsupported")
                    if any("tuple[" in t or "set[" in t for t in annotations(f)) or (
                            f.returns and "set[" in ast.unparse(f.returns)):
                        raise UlfError("this collection needs its original Python representation",f.lineno,"unsupported")
                    if not rules[f] and f.returns and ast.unparse(f.returns).startswith(("list[","dict[")):
                        raise UlfError("preserve the identity of returned objects",f.lineno,"unsupported")
                    if not rules[f] and any(isinstance(n,(ast.FloorDiv,ast.Div,ast.Mod,ast.Subscript))
                                            for stmt in f.body for n in ast.walk(stmt)):
                        raise UlfError("preserve the Python exception type and line",f.lineno,"unsupported")
                    if any(isinstance(n,ast.Return) and isinstance(n.value,ast.Name) and
                           n.value.id in {p.arg for p in f.args.args} and not rules[f] for n in ast.walk(f)):
                        raise UlfError("returning a shared argument must preserve identity",f.lineno,"unsupported")
                self.library=Library(projection,functions,"ulfmixed",list(self.native))
                self.library.ext=EXT
                break
            except UlfError as e:
                owner=next((f for f in self.native.values() if f.lineno<=e.line<=f.end_lineno or any(x[0]==e.line for x in rules[f])),None)
                if owner is None or e.code in ("secret","contract","touches"):
                    raise
                rejected[owner]=e.msg
                del self.native[owner.name]
        if not self.native:
            self.program=({},[],False)

        for f in defs:
            why=rejected.get(f,"")
            backend="real" if why else "blood"
            if why and rules[f]:
                for line,kind,value in rules[f]:
                    if kind=="touches" and set(touch_words(value,line))>=set(TOUCHES):
                        continue
                    raise UlfError(f"'{f.name}' has a {kind} rule and must be native: {why}",line,"contract")
            if why and not server and isinstance(f,ast.FunctionDef) and f.returns and all(annotations(f)) and not rules[f]:
                dynamic=any(isinstance(n,ast.Call) and (not isinstance(n.func,ast.Name) or n.func.id not in self.native)
                            for n in ast.walk(f))
                # Never bind two definitions with the same name to one native entry.
                unique = sum(g.name == f.name for g in defs) == 1
                known = {"str","int","bool","float","object","None","Any","typing.Any","dict","list"}
                known.update(g.name for g in defs if isinstance(g,ast.ClassDef))
                supported = all(t.split("[")[0] in known for t in annotations(f) + [ast.unparse(f.returns)])
                if (unique and supported and (dynamic or "identity" in why or "exception type" in why or "mutable arguments" in why
                                or any(t in {g.name for g in defs if isinstance(g,ast.ClassDef)} for t in annotations(f)))
                        and not f.decorator_list and not f.args.defaults and why != "unbounded Python integer"
                        and not full_bridge.supports(f)):
                    backend="bridge"
                    why="native callback using live Python objects"
            if backend!="real":
                binding=dict(backend=backend,line=f.lineno,types=annotations(f),result=ast.unparse(f.returns).replace(" ","") if f.returns else "",needs=[])
                if backend=="bridge":
                    binding["index"]=len(self.bridge)
                    self.bridge.append(f)
                else:
                    binding["needs"]=sorted(calls(self.program[0][f.name]) & self.native.keys())
                self.bindings[f.name]=binding
            self.entries.append(dict(name=f.name,line=f.lineno,kind="class" if isinstance(f,ast.ClassDef) else "function",backend=backend,reason=why))
        top=[n for n in tree.body if n not in defs]
        if top or not any(e["backend"]=="real" for e in self.entries):
            line=reason.line if any(n.lineno<=reason.line<=n.end_lineno for n in top) else top[0].lineno if top else 1
            self.entries.append(dict(name="main code",line=line,kind="main",backend="real",reason=reason.msg+"; preserve module order and shared state"))

    def package(self,directory):
        d=Path(directory)
        output=d/"app"
        with open(output,"wb") as out:
            out.write(b"#!/usr/bin/env python3\n")
            with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as z:
                host=Path(__file__).with_name("hybrid_host.py").read_text()
                if self.bridge:
                    z.writestr("bridge.so",full_bridge.build(self.bridge,d))
                    host=full_bridge.HOST+"\n"+host
                if self.native:
                    path=d/("libulfmixed."+EXT)
                    _,_,lines,_=cli.compile_blood(self.src,path,lib=lambda funcs:self.library,program=self.program)
                    z.write(path,path.name)
                    z.writestr("native.py",self.library.python(*self.library.tables(lines),"program.ulf"))
                z.writestr("source.py",self.code)
                z.writestr("app.json",json.dumps(dict(bindings=self.bindings,hook=self.hook,serve=self.serve,managed=self.managed)))
                z.writestr("__main__.py",host)
        output.chmod(0o755)
        return output


def execute(a,path,src,reason,server=False):
    from . import hybrid_check
    if getattr(a,"native",False) or getattr(a,"lib",False) or getattr(a,"legacy_python",False):
        raise reason
    if reason.code in ("secret","rule","contract","touches","file","setup","internal","route_unsafe"):
        raise reason
    if getattr(a,"functions",None) or getattr(a,"allow_recursion",False):
        raise UlfError("--functions and --allow-recursion go with --lib",1,"setup")
    if getattr(a,"target",None) or getattr(a,"trust_proofs",False):
        raise UlfError("a mixed program needs the local Python runtime and checked native calls",reason.line,"unsupported")
    folder=os.path.dirname(os.path.abspath(path))
    if reason.code=="import" and not server and "import *" not in reason.msg and "name what you need" not in reason.msg:
        raise reason
    cli.loaded[path]=src
    try:
        plan=Plan(src,reason,server)
    except UlfError as err:
        # The native reader on 3.9 knows a few match patterns. Let an
        # installed newer interpreter handle the rest, without installing it.
        if (err.code == "syntax" and sys.version_info < (3,10)
                and re.search(r"^[ \t]*match\s",src,re.M)
                and os.path.isfile(tool("python")) and not os.environ.get("ULF_PARSER_UPGRADE")):
            compiler=Path(__file__).resolve().parents[1]/"bin"/"ulf"
            env=dict(os.environ, ULF_PARSER_UPGRADE="1", ULF_PYTHON=tool("python"))
            return subprocess.run([tool("python"),"-B",str(compiler),*a.invocation],env=env).returncode
        raise
    if server and missing("python",["fastapi"],folder):
        raise UlfError("this whole app needs real FastAPI. Run: ulf add fastapi",reason.line,"import")
    if a.command=="check":
        return hybrid_check.cmd_check(a,src,plan)
    proof=None
    if cli.z3_path():
        proof=cli.verify(src,None,program=plan.program)
        for r in proof:
            for i in r["items"]:
                if i["kind"]=="rule":
                    raise UlfError(cli.message(i),i["line"],"rule")
    elif plan.program[2]:
        raise UlfError("mixed functions with rules require Z3. Run: ulf add z3",1,"setup")
    if a.command=="receipt":
        note=a.file if a.file.endswith(".proof.json") else receipt.path_for(a.file)
        got=receipt.load(note)
        bad=receipt.compare(got,receipt.file_sha(note[:-11]),src,sha(Path(path).read_bytes()),proof,[],plan=plan)
        for message in bad:
            print("WRONG: "+message)
        if not bad:
            print("the receipt matches the program, source and repeated native checks")
        return int(bool(bad))
    if a.command in ("run","build"):
        real=sum(e["backend"]=="real" for e in plan.entries)
        what="the entire FastAPI application runs" if server else f"{real} of {len(plan.entries)} parts run"
        print(f"note: {what} in real Python: slower, and not proved (see: ulf check {path})",file=sys.stderr)
    own=ready(folder,"python")
    py=command("python",bool(own))
    if own:
        # Match the package helper. Project packages take precedence over
        # ambient user packages and must run under their own interpreter.
        options=["-s"]
    else:
        options=[]
    with tempfile.TemporaryDirectory(prefix="ulf-mixed-") as d:
        app=plan.package(d)
        if a.command=="build":
            out=a.out or os.path.splitext(path)[0]
            note=receipt.path_for(out)
            if os.path.abspath(path) in (os.path.abspath(out),os.path.abspath(note)):
                raise UlfError("the output would replace the source",1,"file")
            receipt.writable(note)
            data=app.read_bytes()
            info=receipt.make(path,src,sha(Path(path).read_bytes()),out,sha(data),proof,
                              None if proof is not None else "Z3 is missing",[],False,cli.blood_bin(),cli.z3_path(),plan=plan)
            cli.copy_out(data,out)
            cli.copy_out((json.dumps(info,indent=2)+"\n").encode(),note,0o666)
            print(f"built {out}  (what was proved: {note})")
            return 0
        env=dict(os.environ,ULF_SOURCE_PATH=path,ULF_PACKAGES=folder,ULF_HELPER_STARTED="1")
        if own:
            env.pop("PYTHONPATH",None)
            env.pop("PYTHONHOME",None)
        if a.command=="run":
            try:
                return subprocess.run([py,*options,str(app),*a.args],env=env).returncode
            except KeyboardInterrupt:
                return 130
            except OSError as e:
                raise UlfError(f"cannot start real Python ({e}). Run: ulf add python",1,"setup")
        if server:
            raise UlfError("compare a server with tests/server_tests.py",1,"unsupported")
        if not a.twice and re.search(r"\b(?:requests|httpx|urllib|socket|aiohttp)\b",src):
            raise UlfError("compare runs twice, add --twice to send requests twice",1,"setup")
        given=Path(a.input).read_bytes() if a.input else b""
        env.setdefault("PYTHONHASHSEED","42")
        got=subprocess.run([py,*options,str(app),*a.args],env=env,input=given,capture_output=True)
        ref=Path(d)/"original.py"
        ref.write_text("import sys, types\nsys.argv[0]="+repr(path)+"\nsys.path[0:1]="+repr([folder]+([own] if own else []))+
                       "\napp = sys.modules['__main__'] = types.ModuleType('__main__')\napp.__file__ = sys.argv[0]"+
                       "\nexec(compile("+repr(plan.code)+",sys.argv[0],'exec'),vars(app))")
        want=subprocess.run([py,*options,str(ref),*a.args],input=given,capture_output=True,env=env)
        def answer(r):
            return (r.returncode,r.stdout,r.stderr.splitlines()[-1:] if r.returncode else [])
        if answer(got)==answer(want):
            print(f"same output: {path}")
            return 0
        print(f"DIFFERENT: {path}\noriginal {answer(want)!r}\nulf {answer(got)!r}")
        return 1
