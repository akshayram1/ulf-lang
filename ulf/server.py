"""Check a FastAPI module as ordinary ulf functions, then add the HTTP boundary.

Request parameters are universally quantified. No validation fact or handler
precondition may be assumed by a proof. The HTTP dispatcher is trusted glue.
"""
import ast
import ipaddress
import os
import re
import subprocess
import tempfile
from copy import deepcopy
from contextvars import ContextVar

from .tree import UlfError, walk, parts
from .front import split
from .emit import Emit, blood_type, text
from .library import calls

active = ContextVar("server_module", default=None)
SCALARS = {"str", "int", "float", "bool"}


def candidate(src):
    return bool(re.search(r"^from\s+fastapi\s+import\b|^import\s+fastapi\b", src, re.M) and
                re.search(r"\bFastAPI\s*\(", src))


def unsupported(node, message):
    raise UlfError("native FastAPI: " + message, getattr(node, "lineno", 1), "server_unsupported")


def name(n):
    return n.id if isinstance(n, ast.Name) else ""


def literal(n, ty):
    try:
        v = ast.literal_eval(n)
    except (ValueError, TypeError):
        unsupported(n, "use a literal default or status")
    if type(v) is not ty:
        unsupported(n, "expected a literal " + ty.__name__)
    return v


def arguments(c, keys, positional):
    if len(c.args) > positional:
        unsupported(c, "unexpected positional arguments")
    values = dict(zip(keys, c.args))
    for k in c.keywords:
        if k.arg not in keys or k.arg in values:
            unsupported(c, f"unsupported or repeated argument '{k.arg}'")
        values[k.arg] = k.value
    return values


def status(n):
    code = literal(n, int)
    if not 200 <= code <= 599 or code in (204, 205, 304):
        unsupported(n, "use an HTTP status that has a JSON body")
    return code


class Plan:
    def __init__(self, src):
        sections = split(src)
        if len(sections) != 1 or sections[0][0] != "python":
            raise UlfError("a native server needs one Python module", 1, "unsupported")
        _, self.code, first = sections[0]
        self.src, self.offset = src, first - 1
        try:
            module = ast.parse(self.code)
            compile(module, "<ulf>", "exec")
        except SyntaxError as e:
            raise UlfError(e.msg, self.offset + (e.lineno or 1), "syntax")
        from .hybrid import check_names
        try:
            check_names(self.code, module)
        except UlfError as e:
            e.line += self.offset
            raise
        self.routes, self.models, self.dataclasses, self.errors = [], {}, set(), {}
        self.host, self.port = "127.0.0.1", 8000
        self.app, self.started = "", False
        try:
            self.module = self.extract(module)
        except UlfError as e:
            e.line += self.offset
            raise

    def param(self, p, annotation, default):
        key = p.arg if isinstance(p, ast.arg) else p.target.id
        t = ast.unparse(annotation).replace(" ", "") if annotation else "str"
        elem = t
        while elem.startswith("list[") and elem.endswith("]"):
            elem = elem[5:-1]
        if elem not in SCALARS | self.classes:
            unsupported(p, f"unsupported request type {t} for {key}")
        r = dict(name=key, type=t)
        if default is not None:
            if isinstance(default, ast.Call):
                unsupported(default, f"{ast.unparse(default.func)} is not a native default")
            if t not in SCALARS:
                unsupported(default, "model and list defaults")
            r["default"] = literal(default, dict(int=int, float=float, str=str, bool=bool)[t])
            if t == "int" and not -(1<<63) <= r["default"] < (1<<63):
                unsupported(default, "a default outside signed 64-bit range")
        return r

    def model(self, c):
        if len(c.bases) == 1 and name(c.bases[0]) == "BaseModel" and not c.decorator_list:
            c.bases = []
            c.decorator_list = [ast.copy_location(ast.Name("dataclass", ast.Load()), c)]
        elif len(c.decorator_list) == 1 and name(c.decorator_list[0]) == "dataclass" and not c.bases:
            self.dataclasses.add(c.name)
        else:
            unsupported(c, "body models must be plain dataclasses or BaseModel classes")
        fields, optional = [], False
        for f in c.body:
            if not isinstance(f, ast.AnnAssign) or not isinstance(f.target, ast.Name):
                unsupported(f, "only typed fields are supported in a model")
            if optional and not f.value and c.name in self.dataclasses:
                raise UlfError("a required field cannot follow a default field", f.lineno)
            optional |= f.value is not None
            fields.append(self.param(f, f.annotation, f.value))
        self.models[c.name] = fields

    def route(self, f):
        d = f.decorator_list[0]
        if len(f.decorator_list) != 1 or not isinstance(d, ast.Call) or not isinstance(d.func, ast.Attribute) or not self.app or name(d.func.value) != self.app:
            unsupported(d, "this decorator or middleware needs real FastAPI")
        if d.func.attr not in ("get","post","put","delete"):
            unsupported(d, f"@{self.app}.{d.func.attr} is not supported")
        opts = arguments(d, ["path","status_code"], 1)
        if "path" not in opts:
            unsupported(d, "expected a route path")
        path = literal(opts["path"], str)
        if not path.startswith("/") or any(("{" in p or "}" in p) and not re.fullmatch(r"\{[A-Za-z_]\w*\}", p) for p in path.split("/")):
            unsupported(d, "use a slash path with whole {name} segments")
        keys = re.findall(r"\{(\w+)\}", path)
        a = f.args
        if a.kwonlyargs or a.posonlyargs or a.vararg or a.kwarg:
            unsupported(f, "use ordinary named parameters")
        if len(keys)!=len(set(keys)) or set(keys)-{p.arg for p in a.args}:
            unsupported(d, "every path placeholder needs one matching parameter")
        params = []
        for p, v in zip(a.args, [None]*(len(a.args)-len(a.defaults))+a.defaults):
            arg = self.param(p, p.annotation, v)
            if not p.annotation:
                p.annotation = ast.copy_location(ast.Name("str", ast.Load()),p)
            arg["source"] = "path" if p.arg in keys else "query" if arg["type"] in SCALARS else "body"
            if arg["source"] == "path" and (v or arg["type"] not in SCALARS):
                unsupported(p, "a path parameter must be a required scalar")
            params.append(arg)
        if sum(p["source"]=="body" for p in params)>1:
            unsupported(f, "use one model for the request body")
        r = dict(method=d.func.attr.upper(),path=path,name=f.name,params=params,
                 status=status(opts["status_code"]) if "status_code" in opts else 200,
                 line=f.lineno+self.offset)
        if any(o["name"]==r["name"] or (o["method"],o["path"])==(r["method"],r["path"]) for o in self.routes):
            unsupported(d, "duplicate route or handler name")
        self.routes.append(r)
        f.decorator_list = []
        f.lineno = d.lineno

    def extract(self, tree):
        self.classes = {f.name for f in tree.body if isinstance(f, ast.ClassDef)}
        kept = []
        for n in tree.body:
            if self.started:
                unsupported(n, "uvicorn.run must be last")
            if isinstance(n, ast.ImportFrom):
                if n.module in ("fastapi","pydantic"):
                    for alias in n.names:
                        allowed = ("FastAPI","HTTPException") if n.module=="fastapi" else ("BaseModel",)
                        if alias.asname or alias.name not in allowed:
                            unsupported(n, f"{alias.name} is not supported")
                    continue
                if n.module not in ("dataclasses", "typing", "__future__"):
                    unsupported(n, f"import from {n.module}")
            elif isinstance(n, ast.Import):
                if len(n.names)==1 and n.names[0].name=="uvicorn" and not n.names[0].asname:
                    continue
                if any(a.name!="math" for a in n.names):
                    unsupported(n, "this import needs the Python runtime")
            elif isinstance(n, ast.ClassDef):
                self.model(n)
            elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and name(n.value.func)=="FastAPI":
                if self.app or len(n.targets)!=1 or not name(n.targets[0]) or n.value.args or n.value.keywords:
                    unsupported(n, "use one app = FastAPI()")
                self.app = name(n.targets[0])
                continue
            elif isinstance(n, ast.FunctionDef):
                if n.decorator_list:
                    self.route(n)
                for x in ast.walk(n):
                    if isinstance(x, ast.Try):
                        unsupported(x, "exception handlers inside a route module")
                    if isinstance(x, ast.Raise):
                        c=x.exc
                        if not isinstance(c, ast.Call) or name(c.func)!="HTTPException" or x.cause:
                            unsupported(x, "only HTTPException may leave a handler")
                        kw=arguments(c,["status_code","detail"],2)
                        if len(kw)!=2:
                            unsupported(x, "HTTPException needs a status_code and detail")
                        line=x.lineno+self.offset
                        if line in self.errors:
                            unsupported(x, "write each HTTPException on a separate line")
                        self.errors[line]=status(kw["status_code"])
                        x.exc=ast.copy_location(ast.Call(ast.Name("ValueError",ast.Load()),[kw["detail"]],[]),c)
            elif isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str):
                continue
            else:
                run=n
                if isinstance(n,ast.If) and len(n.body)==1 and not n.orelse and ast.unparse(n.test)=="__name__ == '__main__'":
                    run=n.body[0]
                if not isinstance(run,ast.Expr) or not isinstance(run.value,ast.Call) or ast.unparse(run.value.func)!="uvicorn.run":
                    unsupported(n, "this app setup or middleware requires real FastAPI")
                kw=arguments(run.value,["app","host","port"],1)
                if not self.app or name(kw.get("app"))!=self.app:
                    unsupported(n,"use uvicorn.run(app)")
                if "host" in kw:
                    self.host=literal(kw["host"],str)
                    if self.host=="localhost":
                        self.host="127.0.0.1"
                    try:
                        ipaddress.IPv4Address(self.host)
                    except ValueError:
                        unsupported(n,"use a numeric IPv4 host")
                if "port" in kw:
                    self.port=literal(kw["port"],int)
                    if not 0 < self.port <= 65535:
                        unsupported(n,"port must be in 1..65535")
                self.started=True
                continue
            kept.append(n)
        if not self.routes:
            unsupported(tree,"no supported routes")
        tree.body=kept
        return ast.fix_missing_locations(tree)

    def typed(self):
        from .cli import typed
        token=active.set(self)
        try:
            return typed(self.src)
        finally:
            active.reset(token)

    def problems(self, program, results):
        funcs=program[0]
        state={r["name"]:r for r in results or ()}
        for route in self.routes:
            label=route['method']+" "+route['path']+" ("+route['name']+")"
            seen, todo=set(),[route["name"]]
            while todo:
                k=todo.pop()
                if k in seen:
                    continue
                seen.add(k)
                f=funcs.get(k)
                r=state.get(k)
                issue=""
                line=f.line if f else route["line"]
                if not f or not r:
                    issue="a repeated proof with Z3 is required"
                elif k==route["name"] and f.requires:
                    issue="unknown request data cannot assume requires. Validate it with an if in the route"
                elif f.reads or f.says or r["exits"] or f.reach.keys()-{"parameters"}:
                    issue="route code cannot use external effects or stop the server"
                elif r["items"]:
                    item=r["items"][0]
                    issue=item["what"]
                    line=item["line"]
                elif r["weak"] or not r["ends"]:
                    issue="unproved dependency, recursive call or loop termination"
                elif any(x.k=="raise" and x.line not in self.errors for x in walk(f.body)):
                    issue="an unhandled error may leave this function"
                else:
                    todo.extend(calls(f))
                if issue:
                    yield dict(line=line, severity="error",code="route_unsafe",function=route["name"],
                               message=f"route {label} is not proved safe in {k}: {issue}")
                    break

    def verify(self,a,program):
        from .cli import verify,open_cache,z3_path,message
        if getattr(a,"no_verify",False) or not z3_path():
            raise UlfError("native routes require Z3 proofs. They cannot be skipped", self.routes[0]["line"], "route_unsafe")
        results=verify(self.src, open_cache(a),program=program)
        for problem in self.problems(program,results):
            raise UlfError(problem["message"],problem["line"],"route_unsafe")
        for r in results:
            for i in r["items"]:
                if i["kind"]=="rule":
                    raise UlfError(message(i),i["line"],"rule")
        return results

    def wrap(self, emit):
        from .server_inputs import generate
        emit.w(generate(self.routes,self.models,self.dataclasses))
        for r in self.routes:
            f=emit.funcs[r["name"]]
            if f.changes:
                raise UlfError("create a new response instead of modifying the request",f.line,"unsupported")
            args=", ".join(f"a{i}: {blood_type(t)}" for i,(_,t) in enumerate(f.params))
            call=f"f_{f.name}("+", ".join(f"a{i}" for i in range(len(f.params)))+")"
            emit.w(f"fn ulf_route_{f.name}({args}) -> UlfResponse {{",f.line)
            if f.throws:
                emit.w(f"    let answer: {blood_type(f.ret)} = try {{ {call}? }} catch {{ err => {{")
                for line,code in self.errors.items():
                    emit.w(f'        if err.line == {line}i64 {{ return UlfResponse {{ status: {code}i64, body: "{{\\"detail\\":${{std.json.encode(err.msg)}}}}", allow: "" }} }}')
                emit.w('        return UlfResponse { status: 500i64, body: "Internal Server Error", allow: "" }\n    } }')
            elif f.ret=="void":
                emit.w("    "+call)
            else:
                emit.w(f"    let answer: {blood_type(f.ret)} = {call}")
            emit.w('    let body: str = ""')
            self.encode(emit,f.ret,"answer",0,f.line)
            emit.w(f'    UlfResponse {{ status: {r["status"]}i64, body: body, allow: "" }}\n}}')

    def encode(self,e,t,v,depth,line):
        w=lambda code:e.w("    "*(depth+1)+code,line)
        if t=="void":
            w('body.push("null")')
        elif t in ("str","i64","bool","f64"):
            w(f"body.push(std.json.encode({v}))")
        elif t.startswith("rec:") and t[4:] in self.models:
            w('body.push("{")')
            for i,(k,ty) in enumerate(e.types[t[4:]]):
                w(f'body.push("{"," if i else ""}\\"{text(k)}\\":")')
                self.encode(e,ty,v+".f_"+k,depth+1,line)
            w('body.push("}")')
        elif t.startswith(("dict[","list[")):
            d=t.startswith("dict[")
            if d and parts(t)[0]!="str":
                raise UlfError("use str keys in a response dictionary",line,"unsupported")
            i="i"+str(depth)
            w('body.push("{")' if d else 'body.push("[")')
            w(f"let {i}: u64 = 0u64")
            w(f'let first{depth}: bool = true')
            w(f'while {i} < {v}{".keys" if d else ""}.len() {{')
            if d:
                w(f'    if !{v}.live[{i}] {{ {i} = {i} + 1u64\n        continue }}')
            w(f'    if !first{depth} {{ body.push(",") }}')
            w(f'    first{depth} = false')
            if d:
                w(f'    body.push(std.json.encode({v}.keys[{i}]))\n        body.push(":")')
            self.encode(e,parts(t)[1] if d else t[5:-1],v+(".vals" if d else "")+f"[{i}]",depth+1,line)
            w(f'    {i} = {i} + 1u64\n    }}')
            w('body.push("}")' if d else 'body.push("]")')
        else:
            raise UlfError("this return type cannot be written to a JSON response",line,"unsupported")

    def build(self,a,program,out):
        from .server_transport import build
        code,_=Emit(*program[:2]).generate(library=self)
        build(code,out,self.host,self.port)
