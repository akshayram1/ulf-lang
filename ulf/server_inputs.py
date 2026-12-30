"""Generate the request decoders for native routes. Request data is never source.

A decoder consumes a complete JSON token. The empty string means absent.
Paths and queries use JSON strings so that validation errors can include
their original input, just like errors inside a model.
"""
from .emit import blood_type, number, text


def q(value):
    return '"' + text(value) + '"'


def core(t):
    if t.startswith("list["):
        return "list[" + core(t[5:-1]) + "]"
    return {"int": "i64", "float": "f64", "bool": "bool", "str": "str"}.get(t, "rec:" + t)


def default(t, value):
    if t == "str":
        return q(value)
    if t.startswith("list[") and value == []:
        return f"Vec.new<{blood_type(core(t[5:-1]))}>()"
    return number(value, core(t))


COMMON = r'''
struct UlfResponse { status: i64, body: str, allow: str }
fn ulf_in_hex(b: u8) -> u8 {
    if b >= 48u8 && b <= 57u8 { return b - 48u8 }
    if b >= 65u8 && b <= 70u8 { return b - 55u8 }
    if b >= 97u8 && b <= 102u8 { return b - 87u8 }
    16u8
}
fn ulf_in_url(s: str, plus: bool) -> str fails { std.Malformed } {
    let b = std.bytes.Bytes.new()
    let i: u64 = 0u64
    while i < s.len() {
        let v = s.byte(i)
        if v == 37u8 && i + 2u64 < s.len() {
            let h = ulf_in_hex(s.byte(i + 1u64))
            let l = ulf_in_hex(s.byte(i + 2u64))
            if h < 16u8 && l < 16u8 {
                b.push_byte(h * 16u8 + l)
                i = i + 3u64
                continue
            }
        }
        b.push_byte(if plus && v == 43u8 { 32u8 } else { v })
        i = i + 1u64
    }
    b.to_str()?
}
fn ulf_in_query(query: str) -> Map<str, str> fails { std.Malformed } {
    let out = Map.new<str, str>()
    for part in query.split("&") {
        let split = part.find("=") ?? part.len()
        let key = ulf_in_url(part[0u64..split], true)?
        let value = if split == part.len() { "" } else { ulf_in_url(part[split + 1u64..part.len()], true)? }
        out.insert(key, std.json.encode(value))
    }
    out
}
fn ulf_in_problem(mut errors: str, loc: str, kind: str, msg: str, raw: str, context: str) {
    if errors.len() >= 4194304u64 { return }
    if !errors.is_empty() { errors.push(",") }
    errors.push("{\"type\":\"$kind\",\"loc\":[$loc],\"msg\":${std.json.encode(msg)},\"input\":$raw$context}")
}
fn ulf_in_missing(mut errors: str, loc: str, parent: str) {
    ulf_in_problem(mut errors, loc, "missing", "Field required", parent, "")
}
fn ulf_in_invalid(errors: str) -> UlfResponse {
    UlfResponse { status: 422i64, body: "{\"detail\":[$errors]}", allow: "" }
}
fn ulf_in_bad_json(s: str, at: u64, expected: str) -> UlfResponse {
    let i = 0u64
    let offset = 0u64
    while i < at && i < s.len() {
        let b = s.byte(i)
        if b < 128u8 || b >= 192u8 { offset = offset + 1u64 }
        i = i + 1u64
    }
    let message = "Expecting value"
    if expected == "str" { message = "Expecting property name enclosed in double quotes" }
    if expected == "`:`" { message = "Expecting ':' delimiter" }
    if expected.contains("`,`") { message = "Expecting ',' delimiter" }
    if expected == "extra" { message = "Extra data" }
    if expected == "a JSON value" && at < s.len() && s.byte(at) == 34u8 { message = "Unterminated string starting at" }
    let errors: str = ""
    ulf_in_problem(mut errors, "\"body\",$offset", "json_invalid", "JSON decode error", "{}", ",\"ctx\":{\"error\":${std.json.encode(message)}}")
    ulf_in_invalid(errors)
}
fn ulf_in_body(s: str) -> str fails { std.json.Bad } {
    let bytes = std.bytes.of_str(s)
    let cur = std.json.Cursor.new(bytes)
    cur.skip_value()?
    if !cur.at_end() {
        let i = cur.offset()
        while i < s.len() && (s.byte(i) == 32u8 || s.byte(i) == 9u8 || s.byte(i) == 13u8 || s.byte(i) == 10u8) {
            i = i + 1u64
        }
        fail std.json.Bad { at: i, expected: "extra", found: .Null }
    }
    s.trim()
}
fn ulf_in_value(raw: str) -> str {
    if raw.starts_with("\"") { std.json.decode<str>(raw) ?? "" } else { raw.clone() }
}
fn ulf_in_str(raw: str, loc: str, mut errors: str) -> str {
    if raw.starts_with("\"") { return ulf_in_value(raw) }
    ulf_in_problem(mut errors, loc, "string_type", "Input should be a valid string", raw, "")
    ""
}
fn ulf_in_number(raw: str) -> bool {
    !raw.is_empty() && (raw.starts_with("-") || (raw.byte(0u64) >= 48u8 && raw.byte(0u64) <= 57u8))
}
fn ulf_in_bool(raw: str, loc: str, mut errors: str) -> bool {
    let s = std.text.ascii_lower_str(ulf_in_value(raw))
    if s == "true" || s == "t" || s == "yes" || s == "y" || s == "on" || s == "1" { return true }
    if s == "false" || s == "f" || s == "no" || s == "n" || s == "off" || s == "0" { return false }
    if ulf_in_number(raw) {
        let v = std.num.parse_f64(raw) ?? 2.0f64
        if v == 0.0f64 || v == 1.0f64 { return v == 1.0f64 }
        if v > -9223372036854775808.0f64 && v < 9223372036854775808.0f64 && v.to_i64().to_f64() != v {
            ulf_in_problem(mut errors, loc, "bool_type", "Input should be a valid boolean", raw, "")
            return false
        }
    }
    if raw.starts_with("\"") || ulf_in_number(raw) {
        ulf_in_problem(mut errors, loc, "bool_parsing", "Input should be a valid boolean, unable to interpret input", raw, "")
    } else {
        ulf_in_problem(mut errors, loc, "bool_type", "Input should be a valid boolean", raw, "")
    }
    false
}
fn ulf_in_clean(raw: str) -> str {
    let s = ulf_in_value(raw).trim()
    let i: u64 = 0u64
    while i < s.len() {
        if s.byte(i) == 95u8 {
            if i == 0u64 || i + 1u64 == s.len() || ulf_in_hex(s.byte(i - 1u64)) >= 10u8 || ulf_in_hex(s.byte(i + 1u64)) >= 10u8 {
                return ""
            }
        }
        i = i + 1u64
    }
    s.replace("_", "")
}
fn ulf_in_float(raw: str, loc: str, mut errors: str) -> f64 {
    if raw == "true" { return 1.0f64 }
    if raw == "false" { return 0.0f64 }
    if raw.starts_with("\"") || ulf_in_number(raw) {
        let v = try { std.num.parse_f64(ulf_in_clean(raw))? } catch {
            std.Malformed { .. } => {
                ulf_in_problem(mut errors, loc, "float_parsing", "Input should be a valid number, unable to parse string as a number", raw, "")
                return 0.0f64
            }
        }
        if v.is_finite() { return v }
        ulf_in_problem(mut errors, loc, "finite_number", "Input should be a finite number", raw, "")
    } else {
        ulf_in_problem(mut errors, loc, "float_type", "Input should be a valid number", raw, "")
    }
    0.0f64
}
fn ulf_in_int(raw: str, loc: str, mut errors: str) -> i64 {
    if raw == "true" { return 1i64 }
    if raw == "false" { return 0i64 }
    let s = ulf_in_clean(raw)
    if ulf_in_number(raw) && (s.contains(".") || s.contains("e") || s.contains("E")) {
        let v = std.num.parse_f64(s) ?? 1.0e30f64
        if v >= -9223372036854775808.0f64 && v < 9223372036854775808.0f64 {
            let n = v.to_i64()
            if n.to_f64() == v { return n }
        }
        ulf_in_problem(mut errors, loc, "int_from_float", "Input should be a valid integer, got a number with a fractional part", raw, "")
        return 0i64
    }
    if !raw.starts_with("\"") && !ulf_in_number(raw) {
        ulf_in_problem(mut errors, loc, "int_type", "Input should be a valid integer", raw, "")
        return 0i64
    }
    let dot = s.find(".") ?? s.len()
    if dot + 1u64 < s.len() && s[dot + 1u64..s.len()].clone().replace("0", "").is_empty() { s = s[0u64..dot].clone() }
    try { std.num.parse_i64(s)? } catch {
        std.Malformed { .. } => {
            ulf_in_problem(mut errors, loc, "int_parsing", "Input should be a valid integer, unable to parse string as an integer", raw, "")
            0i64
        },
        std.Overflow { .. } => {
            ulf_in_problem(mut errors, loc, "int_parsing_size", "Input should be a valid integer, exceeded maximum size", raw, "")
            0i64
        }
    }
}
'''


LIST = r'''
fn @NAME(raw: str, loc: str, mut errors: str) -> Vec<@TYPE> {
    let out = Vec.new<@TYPE>()
    if !raw.starts_with("[") {
        ulf_in_problem(mut errors, loc, "list_type", "Input should be a valid list", raw, "")
        return out
    }
    let bytes = std.bytes.of_str(raw)
    let cur = std.json.Cursor.new(bytes)
    while errors.len() < 4194304u64 {
        let .Some(item) = cur.next_elem() ?? .None else { break }
        let part = std.text.from_utf8_slice(item.raw() ?? []) ?? ""
        out.push(@READ(part, "$loc,${out.len()}", mut errors))
    }
    out
}
'''


class Inputs:
    def __init__(self, models, dataclasses):
        self.models, self.dataclasses = models, dataclasses
        self.functions = [COMMON]
        self.readers = {t: "ulf_in_" + t for t in ("str", "int", "bool", "float")}

    def empty(self, t):
        if t in self.models:
            fields = [f"f_{f['name']}: {self.empty(f['type'])}" for f in self.models[t]]
            return f"S_{t} {{ " + ", ".join(fields) + " }"
        return default(t, [] if t.startswith("list[") else {"int": 0, "bool": False, "str": "", "float": 0.0}[t])

    def reader(self, t):
        if t not in self.readers:
            name = self.readers[t] = f"ulf_in_read{len(self.readers)}"
            if t.startswith("list["):
                el = t[5:-1]
                self.functions.append(LIST.replace("@NAME", name).replace("@TYPE", blood_type(core(el))).replace("@READ", self.reader(el)))
            else:
                self.functions.append(self.model(name, t))
        return self.readers[t]

    def binding(self, f, i, loc, parent="\"null\""):
        t = f["type"]
        if "default" in f:
            missing = default(t, f["default"])
        else:
            missing = f"ulf_in_missing(mut errors, {loc}, {parent})\n            {self.empty(t)}"
        return f'''let param{i}: {blood_type(core(t))} = if raw{i}.is_empty() {{
            {missing}
        }} else {{ {self.reader(t)}(raw{i}, {loc}, mut errors) }}'''

    def model(self, name, t):
        fields = self.models[t]
        if t in self.dataclasses:
            issue = r'"dataclass_type", "Input should be a dictionary or an instance of @", raw, ",\"ctx\":{\"class_name\":\"@\"}"'.replace("@", t)
        else:
            issue = '"model_attributes_type", "Input should be a valid dictionary or object to extract fields from", raw, ""'
        head = [f'''fn {name}(raw: str, loc: str, mut errors: str) -> S_{t} {{
    if !raw.starts_with("{{") {{
        ulf_in_problem(mut errors, loc, {issue})
        return {self.empty(t)}
    }}
    let bytes = std.bytes.of_str(raw)
    let cur = std.json.Cursor.new(bytes)''']
        # Keep the last duplicate key, as json.loads does. Validate in the
        # class declaration order, including when input keys were reordered.
        head += [f'let raw{i}: str = ""' for i in range(len(fields))]
        head.append('while true {\n        let .Some(item) = cur.next_field() ?? .None else { break }')
        for i, field in enumerate(fields):
            head.append(f'    if item.key_eq({q(field["name"])}) {{ raw{i} = std.text.from_utf8_slice(item.value.raw() ?? []) ?? "" }}')
        head.append("}")
        values = []
        for i, field in enumerate(fields):
            loc = r'"$loc,\"@\""'.replace("@", field["name"])
            head.append(self.binding(field, i, loc, "raw"))
            values.append(f'f_{field["name"]}: param{i}')
        head.append(f"S_{t} {{ " + ", ".join(values) + " }\n}\n")
        return "\n    ".join(head)

    def route(self, r, index):
        parts = r["path"].split("/")
        checks = [f"parts.len() == {len(parts)}u64"]
        path = {}
        for i, part in enumerate(parts):
            if part.startswith("{") and part.endswith("}"):
                path[part[1:-1]] = i
                checks.append(f"!parts[{i}u64].is_empty()")
            else:
                checks.append(f"parts[{i}u64] == {q(part)}")
        method = q(r["method"].upper())
        test = " && ".join(checks)
        match = f'''    if {test} {{
        if method == {method} {{ return ulf_in_route{index}(parts, query, body) }}
        if allow.is_empty() {{ allow = {method} }}
    }}'''
        code = [f'''fn ulf_in_route{index}(parts: Vec<str>, query: Map<str, str>, body: str) -> UlfResponse {{
    let errors: str = ""''']
        if any(f["source"] == "body" for f in r["params"]):
            code.append('''let raw_body = if body.is_empty() { "" } else {
        try { ulf_in_body(body)? } catch {
            std.json.Bad { at, expected, .. } => { return ulf_in_bad_json(body, at, expected) }
        }
    }''')
        for source in ("path", "query", "body"):
            for i, f in enumerate(r["params"]):
                if f["source"] != source:
                    continue
                name = f["name"]
                loc = q('"' + source + '","' + name + '"')
                if source == "path":
                    value = f"std.json.encode(parts[{path[name]}u64])"
                elif source == "query":
                    value = f'query.get({q(name)}) ?? ""'
                else:
                    loc = q('"body"')
                    value = 'if raw_body == "null" { "" } else { raw_body.clone() }'
                code.append(f"let raw{i} = {value}")
                code.append(self.binding(f, i, loc))
        code.append("if !errors.is_empty() { return ulf_in_invalid(errors) }")
        args = ", ".join(f"param{i}" for i in range(len(r["params"])))
        code.append(f'ulf_route_{r["name"]}({args})\n}}\n')
        self.functions.append("\n    ".join(code))
        return match


def generate(routes, models, dataclasses=None):
    """Emit the native request/response interface and one checked decoder per type."""
    inputs = Inputs(models, set(models) if dataclasses is None else dataclasses)
    dispatch = [inputs.route(r, i) for i, r in enumerate(routes)]
    return "\n".join(inputs.functions) + r'''
fn ulf_dispatch(method: str, target: str, body: str) -> UlfResponse {
    let split = target.find("?") ?? target.len()
    let path = try { ulf_in_url(target[0u64..split], false)? } catch {
        std.Malformed { .. } => { return UlfResponse { status: 400i64, body: "{\"detail\":\"Invalid UTF-8 in path\"}", allow: "" } }
    }
    let parts = path.split("/")
    let query = if split == target.len() { Map.new<str, str>() } else {
        try { ulf_in_query(target[split + 1u64..target.len()])? } catch {
            std.Malformed { .. } => { return UlfResponse { status: 400i64, body: "{\"detail\":\"Invalid UTF-8 in query\"}", allow: "" } }
        }
    }
    let allow: str = ""
''' + "\n".join(dispatch) + r'''
    if !allow.is_empty() {
        return UlfResponse { status: 405i64, body: "{\"detail\":\"Method Not Allowed\"}", allow: allow }
    }
    UlfResponse { status: 404i64, body: "{\"detail\":\"Not Found\"}", allow: "" }
}
'''
