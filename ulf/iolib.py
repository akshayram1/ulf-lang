"""Files and JSON: what a program gets from outside, or sends there.

The prover knows nothing about answers from outside, so every read counts as "it can be anything, and it can stop".
When something does not fit, the program stops and says why. Every function here gets the .ulf line for that message.
"""
import re

from .tree import FLOATS, HAS, INTS, VALUE, composite, held, is_opt, parts

ODD = "json__h0"  # a hidden field: this object came from JSON with other fields, or with its fields in another order

FILE_WHY = "a file can be missing, closed, not text, or refused by the computer"
JSON_WHY = "the JSON may not fit this type"
# name: (types of the values it takes, type of the result, how it can stop: None means never). In C, "fopen" gives NULL instead of stopping.
FILES = {
    "ftext": (["str"], "str", FILE_WHY), "flines": (["str"], "list[str]", FILE_WHY), "fwrite": (["str", "str"], "void", FILE_WHY),
    "fappend": (["str", "str"], "void", FILE_WHY), "fputlines": (["str", "list[str]"], "void", FILE_WHY),
    "fexists": (["str"], "bool", None), "fisfile": (["str"], "bool", None), "fremove": (["str"], "void", FILE_WHY), "fremoved": (["str"], "i64", FILE_WHY),
    "fopen": (["str", "i64"], "file", FILE_WHY), "hread": (["file"], "str", FILE_WHY), "hline": (["file"], "str", FILE_WHY),
    "hlines": (["file"], "list[str]", FILE_WHY), "hput": (["file", "str"], "void", FILE_WHY), "hbyte": (["file"], "i64", FILE_WHY),
    "hputb": (["file", "i64"], "void", FILE_WHY), "hclose": (["file"], "void", FILE_WHY),
}

STOP = r'''
/// Says why, then stops. ulf shows the line; a finished program prints the sentence itself.
fn ulf_stop(line: i64, why: str) needs { std.sys.Stdio } {
    std.sys.Stdio.eprintln("stopped on line $line: $why")
    assert false
}
'''

BLOOD_FILES = STOP + r'''
struct UlfWho { kind: i64, inode: u64, dev: u64 }
/// What stands at this path, behind any links. kind: 0 nothing, 1 a file, 2 something else, 3 a folder
fn ulf_f_who(path: str) -> UlfWho needs { std.sys.Fs } {
    let real: str = std.sys.Fs.resolve(path) ?? ""
    if real.len() == 0u64 { return UlfWho { kind: 0i64, inode: 0u64, dev: 0u64 } }
    try {
        let s: std.sys.Stat = std.sys.Fs.stat(real)?
        UlfWho { kind: if s.kind == std.sys.FileKind.File { 1i64 } else { if s.kind == std.sys.FileKind.Dir { 3i64 } else { 2i64 } }, inode: s.inode, dev: s.dev }
    } catch { std.sys.IoError { .. } => UlfWho { kind: 0i64, inode: 0u64, dev: 0u64 } }
}
fn ulf_f_code(k: std.sys.IoKind) -> i64 {
    if k == std.sys.IoKind.NotFound { return 1i64 }
    if k == std.sys.IoKind.Denied { return 2i64 }
    if k == std.sys.IoKind.IsDir { return 3i64 }
    if k == std.sys.IoKind.NotDir { return 4i64 }
    5i64
}
/// A file operation did not work. how: 1 read, 2 write, 3 remove. C has no errors to catch.
fn ulf_f_fail(path: str, k: i64, how: i64, u: i64, line: i64) needs { std.sys.Stdio, std.sys.Fs } {
    let reason: str = if k == 1i64 { "there is no such file or folder" } else { if k == 2i64 { "this is not allowed" } else { if k == 3i64 { "it is a folder" } else { if k == 4i64 { "a part of the path is not a folder" } else { "the computer refused" } } } }
    let why: str = "cannot ${if how == 1i64 { "read" } else { if how == 2i64 { "write" } else { "remove" } }} '$path': $reason"
    if k == 5i64 || u == 2i64 || (how == 3i64 && k == 3i64 && u != 3i64) { ulf_stop(line, why) }
    if u == 0i64 {
        let q: str = ulf_repr(path)
        if k == 1i64 { ulf_raise(line, K(python.FileNotFoundError), "[Errno 2] No such file or directory: $q", why) }
        if k == 2i64 { ulf_raise(line, K(python.PermissionError), "[Errno 13] Permission denied: $q", why) }
        if k == 3i64 { ulf_raise(line, K(python.IsADirectoryError), "[Errno 21] Is a directory: $q", why) }
        ulf_raise(line, K(python.NotADirectoryError), "[Errno 20] Not a directory: $q", why)
    }
    if u == 1i64 {
        let what: str = if k == 1i64 { "ENOENT: no such file or directory" } else { if k == 2i64 { "EACCES: permission denied" } else { if k == 3i64 { "EISDIR: illegal operation on a directory" } else { "ENOTDIR: not a directory" } } }
        ulf_raise(line, K(js.Error), if k == 3i64 && how == 1i64 { "$what, read" } else { "$what, ${if how == 3i64 { "unlink" } else { "open" }} '$path'" }, why)
    }
    if u == 4i64 {
        if k == 1i64 { ulf_raise(line, K(java.NoSuchFileException), path, why) }
        if k == 2i64 { ulf_raise(line, K(java.AccessDeniedException), path, why) }
        if k == 3i64 && how == 1i64 { ulf_raise(line, K(java.IOException), "Is a directory", why) }
        ulf_raise(line, K(java.FileSystemException), if k == 3i64 { "$path: Is a directory" } else { "$path: Not a directory" }, why)
    }
    if path.len() == 0u64 { ulf_raise(line, K(csharp.ArgumentException), "The value cannot be an empty string. (Parameter 'path')", why) }
    if k == 2i64 || k == 3i64 { ulf_raise(line, K(csharp.UnauthorizedAccessException), why, why) }
    if k == 1i64 && how == 1i64 {
        let cut: u64 = path.len()
        while cut > 0u64 && path.byte(cut - 1u64) != 47u8 { cut = cut - 1u64 }
        if cut == 0u64 || ulf_f_who(ulf_part(path, 0u64, cut)).kind == 3i64 { ulf_raise(line, K(csharp.FileNotFoundException), why, why) }
    }
    ulf_raise(line, K(csharp.DirectoryNotFoundException), why, why)
}
/// The program must not touch a file that it still holds open: the real languages keep part of it in memory then.
fn ulf_f_free(path: str, w: UlfWho, how: i64, u: i64, line: i64, f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    if w.kind == 3i64 && u != 2i64 { ulf_f_fail(path, 3i64, how, u, line) }
    if w.kind == 2i64 || w.kind == 3i64 { ulf_stop(line, "'$path' is not a plain file") }
    let i: u64 = 0u64
    while w.kind == 1i64 && i < f.files.len() {
        if f.files[i].mode > (if how > 1i64 { 0i64 } else { 1i64 }) && f.files[i].inode == w.inode && f.files[i].dev == w.dev {
            ulf_stop(line, "'$path' is still open in this program; close it first")
        }
        i = i + 1u64
    }
}
fn ulf_f_load(path: str, u: i64, line: i64, f: UlfIn) -> std.bytes.Bytes needs { std.sys.Stdio, std.sys.Fs } {
    ulf_f_free(path, ulf_f_who(path), 1i64, u, line, f)
    let out: std.bytes.Bytes = std.bytes.Bytes.new()
    let k: i64 = 0i64
    try { std.sys.Fs.read_into(path, mut out)? } catch { std.sys.IoError { kind, .. } => k = ulf_f_code(kind) }
    if k > 0i64 { ulf_f_fail(path, k, 1i64, u, line) }
    out
}
fn ulf_f_store(path: str, d: [u8], how: std.sys.OpenHow) needs { std.sys.Fs } fails { std.sys.IoError } {
    let fd: std.os.Fd = std.sys.Fs.open(path, how)?
    defer std.sys.Fs.close_quiet(move fd)
    std.sys.Fs.write_all(fd, d)?
}
fn ulf_f_save(path: str, d: [u8], more: bool) -> i64 needs { std.sys.Fs } {
    let k: i64 = 0i64
    try { ulf_f_store(path, d, if more { std.sys.OpenHow.Append } else { std.sys.OpenHow.Truncate })? } catch { std.sys.IoError { kind, .. } => k = ulf_f_code(kind) }
    k
}
/// whole: Python has read nothing else of this file yet, so it raises its error here too.
fn ulf_f_utf8(d: [u8], whole: bool, line: i64) -> str needs { std.sys.Stdio } {
    let good: bool = true
    let s: str = std.text.from_utf8_slice(d) ?? ulf_bad(mut good)
    if !good && whole { ulf_raise(line, K(python.UnicodeDecodeError), "this file is not UTF-8 text", "this file is not UTF-8 text") }
    if !good { ulf_stop(line, "this file is not UTF-8 text") }
    s
}
/// Python turns \r\n and \r into \n while reading.
fn ulf_f_plain(move d: std.bytes.Bytes) -> std.bytes.Bytes {
    let from: std.bytes.Bytes = d
    if from.view_of().find_byte(0u64, from.len(), 13u8) == from.len() { return from }
    let out: std.bytes.Bytes = std.bytes.Bytes.new()
    let i: u64 = 0u64
    while i < from.len() {
        let b: u8 = from.byte(i)
        if b == 13u8 {
            out.push_byte(10u8)
            if i + 1u64 < from.len() && from.byte(i + 1u64) == 10u8 { i = i + 1u64 }
        } else { out.push_byte(b) }
        i = i + 1u64
    }
    out
}
fn ulf_in_ftext(path: str, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio, std.sys.Fs } {
    let d: std.bytes.Bytes = ulf_f_load(path, u, line, f)
    if u == 0i64 { d = ulf_f_plain(move d) }
    let skip: u64 = if u == 3i64 && d.len() >= 3u64 && d.byte(0u64) == 239u8 && d.byte(1u64) == 187u8 && d.byte(2u64) == 191u8 { 3u64 } else { 0u64 }
    ulf_f_utf8(d.view_range(skip, d.len()), u == 0i64, line)
}
/// File.ReadAllLines of C#: \n, \r and \r\n end a line.
fn ulf_in_flines(path: str, u: i64, line: i64, mut f: UlfIn) -> Vec<str> needs { std.sys.Stdio, std.sys.Fs } {
    let s: str = ulf_in_ftext(path, u, line, mut f)
    let out: Vec<str> = []
    let from: u64 = 0u64
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        if b == 10u8 || b == 13u8 {
            out.push(ulf_part(s, from, i))
            if b == 13u8 && i + 1u64 < s.len() && s.byte(i + 1u64) == 10u8 { i = i + 1u64 }
            from = i + 1u64
        }
        i = i + 1u64
    }
    if from < s.len() { out.push(ulf_part(s, from, s.len())) }
    out
}
fn ulf_in_fwrite(path: str, s: str, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    ulf_f_free(path, ulf_f_who(path), 2i64, u, line, f)
    let k: i64 = ulf_f_save(path, s, false)
    if k > 0i64 { ulf_f_fail(path, k, 2i64, u, line) }
}
fn ulf_in_fappend(path: str, s: str, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    ulf_f_free(path, ulf_f_who(path), 2i64, u, line, f)
    let k: i64 = ulf_f_save(path, s, true)
    if k > 0i64 { ulf_f_fail(path, k, 2i64, u, line) }
}
fn ulf_in_fputlines(path: str, xs: Vec<str>, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    let s: str = ""
    let i: u64 = 0u64
    while i < xs.len() {
        s.push(xs[i])
        s.push("\n")
        i = i + 1u64
    }
    ulf_in_fwrite(path, s, u, line, mut f)
}
fn ulf_in_fexists(path: str, u: i64, line: i64, mut f: UlfIn) -> bool needs { std.sys.Fs } { ulf_f_who(path).kind > 0i64 }
fn ulf_in_fisfile(path: str, u: i64, line: i64, mut f: UlfIn) -> bool needs { std.sys.Fs } {
    let k: i64 = ulf_f_who(path).kind
    k == 1i64 || (u == 3i64 && k == 2i64)
}
fn ulf_in_fremove(path: str, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    let w: UlfWho = ulf_f_who(path)
    ulf_f_free(path, w, 3i64, u, line, f)
    if u == 3i64 && w.kind == 0i64 {  // C#: a missing file is fine, a missing folder is not
        let cut: u64 = path.len()
        while cut > 0u64 && path.byte(cut - 1u64) != 47u8 { cut = cut - 1u64 }
        if path.len() == 0u64 || (cut > 0u64 && ulf_f_who(ulf_part(path, 0u64, cut)).kind != 3i64) { ulf_f_fail(path, 1i64, 3i64, u, line) }
        return
    }
    let k: i64 = 0i64
    try { std.sys.Fs.remove(path)? } catch { std.sys.IoError { kind, .. } => k = ulf_f_code(kind) }
    if k > 0i64 { ulf_f_fail(path, k, 3i64, u, line) }
}
fn ulf_in_fremoved(path: str, u: i64, line: i64, mut f: UlfIn) -> i64 needs { std.sys.Stdio, std.sys.Fs } {
    ulf_f_free(path, ulf_f_who(path), 3i64, u, line, f)
    try { std.sys.Fs.remove(path)?
        0i64 } catch { std.sys.IoError { .. } => -1i64 }
}
/// how: 1 read, 2 write, 3 add at the end. The answer is a number: its place in the list of open files, from 1. 0 is NULL.
fn ulf_in_fopen(path: str, how: i64, u: i64, line: i64, mut f: UlfIn) -> i64 needs { std.sys.Stdio, std.sys.Fs } {
    let w: UlfWho = ulf_f_who(path)
    let d: std.bytes.Bytes = std.bytes.Bytes.new()
    if how == 1i64 {
        if u == 2i64 && w.kind == 0i64 { return 0i64 }
        d = ulf_f_load(path, u, line, f)
        if u == 0i64 { d = ulf_f_plain(move d) }
    } else {
        ulf_f_free(path, w, 2i64, u, line, f)
        let k: i64 = 0i64
        try { ulf_f_store(path, d.view_of(), if how == 3i64 { std.sys.OpenHow.Append } else { std.sys.OpenHow.Truncate })? } catch { std.sys.IoError { kind, .. } => k = ulf_f_code(kind) }
        if k > 0i64 {
            if u == 2i64 { return 0i64 }
            ulf_f_fail(path, k, 2i64, u, line)
        }
        w = ulf_f_who(path)
    }
    f.files.push(UlfFile { path: path.clone(), data: d, at: 0u64, mode: if how == 1i64 { 1i64 } else { 2i64 }, inode: w.inode, dev: w.dev })
    f.files.len().to_i64()
}
fn ulf_f_at(h: i64, mode: i64, line: i64, f: UlfIn) -> u64 needs { std.sys.Stdio } {
    if h == 0i64 { ulf_stop(line, "this file could not be opened (fopen gave NULL)") }
    let i: u64 = (h - 1i64).to_u64()
    let now: i64 = f.files[i].mode
    if now == 0i64 { ulf_stop(line, "this file is already closed") }
    if mode > 0i64 && mode != now { ulf_stop(line, if mode == 1i64 { "this file is open for writing, not for reading" } else { "this file is open for reading, not for writing" }) }
    i
}
/// Python decodes a small file completely at its first read, so its error comes there. In a bigger file ulf does not know the place.
fn ulf_f_first(i: u64, u: i64, line: i64, f: UlfIn) needs { std.sys.Stdio } {
    if u == 0i64 && f.files[i].at == 0u64 { let _ = ulf_f_utf8(f.files[i].data.view_of(), f.files[i].data.len() <= 8192u64, line) }
}
fn ulf_in_hread(h: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio } {
    let i: u64 = ulf_f_at(h, 1i64, line, f)
    ulf_f_first(i, u, line, f)
    let end: u64 = f.files[i].data.len()
    let s: str = ulf_f_utf8(f.files[i].data.view_range(f.files[i].at, end), false, line)
    f.files[i].at = end
    s
}
/// One line with its \n. Empty at the end of the file.
fn ulf_in_hline(h: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio } {
    let i: u64 = ulf_f_at(h, 1i64, line, f)
    ulf_f_first(i, u, line, f)
    let end: u64 = f.files[i].data.len()
    let from: u64 = f.files[i].at
    let to: u64 = f.files[i].data.view_of().find_byte(from, end, 10u8)
    if to < end { to = to + 1u64 }
    let s: str = ulf_f_utf8(f.files[i].data.view_range(from, to), false, line)
    f.files[i].at = to
    s
}
fn ulf_in_hlines(h: i64, u: i64, line: i64, mut f: UlfIn) -> Vec<str> needs { std.sys.Stdio } {
    let out: Vec<str> = []
    let s: str = ulf_in_hline(h, u, line, mut f)
    while s.len() > 0u64 {
        out.push(s)
        s = ulf_in_hline(h, u, line, mut f)
    }
    out
}
fn ulf_in_hbyte(h: i64, u: i64, line: i64, mut f: UlfIn) -> i64 needs { std.sys.Stdio } {
    let i: u64 = ulf_f_at(h, 1i64, line, f)
    let at: u64 = f.files[i].at
    if at >= f.files[i].data.len() { return -1i64 }
    f.files[i].at = at + 1u64
    f.files[i].data.byte(at).to_i64()
}
fn ulf_f_flush(i: u64, least: u64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    if f.files[i].data.len() < least { return }
    if ulf_f_save(f.files[i].path, f.files[i].data.view_of(), true) > 0i64 { ulf_stop(line, "cannot write '${f.files[i].path}'") }
    f.files[i].data.clear()
}
fn ulf_in_hput(h: i64, s: str, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    let i: u64 = ulf_f_at(h, 2i64, line, f)
    f.files[i].data.push_str(s)
    ulf_f_flush(i, 65536u64, line, mut f)
}
fn ulf_in_hputb(h: i64, b: i64, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    let i: u64 = ulf_f_at(h, 2i64, line, f)
    f.files[i].data.push_byte((b & 255i64).to_u8())
    ulf_f_flush(i, 65536u64, line, mut f)
}
fn ulf_in_hclose(h: i64, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    let i: u64 = ulf_f_at(h, 0i64, line, f)
    if f.files[i].mode == 2i64 { ulf_f_flush(i, 1u64, line, mut f) }
    f.files[i].mode = 0i64
    f.files[i].data = std.bytes.Bytes.new()
}
/// The end of the program closes what is still open.
fn ulf_f_end(mut f: UlfIn) needs { std.sys.Stdio, std.sys.Fs } {
    let i: u64 = 0u64
    while i < f.files.len() {
        if f.files[i].mode == 2i64 { ulf_f_flush(i, 1u64, 0i64, mut f) }
        i = i + 1u64
    }
}
'''

# u is the language: 0 Python, 1 JavaScript, 3 C#. floats: Python's json.loads(text, parse_int=float)
BLOOD_JSON = r'''
struct UlfJson { s: str, at: u64, u: i64, line: i64, floats: bool }
fn ulf_j_new(s: str, u: i64, line: i64, floats: bool) -> UlfJson { UlfJson { s: s.clone(), at: 0u64, u: u, line: line, floats: floats } }
/// The JSON is not what the type says. Real Python and JavaScript would go on, so no try catches this. Broken JSON comes first: they do notice that.
fn ulf_j_stop(j: UlfJson, what: str, why: str) needs { std.sys.Stdio } {
    ulf_j_check(j)
    ulf_stop(j.line, "this JSON does not fit: $what $why (at byte ${j.at + 1u64} of the text)")
}
/// The same, where C# raises an error.
fn ulf_j_fit(j: UlfJson, what: str, why: str) needs { std.sys.Stdio } {
    if j.u == 3i64 { ulf_j_raise(j, "this JSON does not fit: $what $why (at byte ${j.at + 1u64} of the text)") }
    ulf_j_stop(j, what, why)
}
fn ulf_j_check(j: UlfJson) needs { std.sys.Stdio } {
    let k: UlfJson = ulf_j_new(j.s, j.u, j.line, j.floats)
    ulf_j_skip(mut k, 0i64)
    ulf_j_end(mut k)
}
/// P(**json.loads(text)) with other fields than P has.
fn ulf_j_args(j: UlfJson, what: str, msg: str, why: str) needs { std.sys.Stdio } {
    ulf_j_check(j)
    ulf_raise(j.line, K(python.TypeError), "$what.__init__() $msg", "this JSON does not fit: $what $why (at byte ${j.at + 1u64} of the text)")
}
fn ulf_j_raise(j: UlfJson, why: str) needs { std.sys.Stdio } {
    ulf_raise(j.line, if j.u == 0i64 { K(python.JSONDecodeError) } else { if j.u == 1i64 { K(js.SyntaxError) } else { K(csharp.JsonException) } }, why, why)
}
fn ulf_j_bad(j: UlfJson) needs { std.sys.Stdio } {
    ulf_j_raise(j, if j.at >= j.s.len() { "this is not complete JSON: it ends too early" } else { "this is not correct JSON (at byte ${j.at + 1u64} of the text)" })
}
@inline
fn ulf_j_look(j: UlfJson) -> u8 { if j.at < j.s.len() { j.s.byte(j.at) } else { 0u8 } }
fn ulf_j_ws(mut j: UlfJson) {
    while j.at < j.s.len() {
        let b: u8 = j.s.byte(j.at)
        if b != 32u8 && b != 10u8 && b != 13u8 && b != 9u8 { return }
        j.at = j.at + 1u64
    }
}
fn ulf_j_eat(mut j: UlfJson, b: u8) -> bool {
    ulf_j_ws(mut j)
    if ulf_j_look(j) != b { return false }
    j.at = j.at + 1u64
    true
}
fn ulf_j_need(mut j: UlfJson, b: u8) needs { std.sys.Stdio } { if !ulf_j_eat(mut j, b) { ulf_j_bad(j) } }
/// Starts a list, an object or a text, or says what stands there instead.
fn ulf_j_open(mut j: UlfJson, b: u8, what: str, kind: str) needs { std.sys.Stdio } {
    if !ulf_j_eat(mut j, b) { ulf_j_wrong(mut j, what, kind) }
}
fn ulf_j_wrong(mut j: UlfJson, what: str, kind: str) needs { std.sys.Stdio } {
    let c: u8 = ulf_j_look(j)
    let simple: bool = kind != "text" && kind != "a list" && kind != "an object"  // in C# the others can be null
    if c == 110u8 && simple && ulf_j_word(mut j, "null") { ulf_j_fit(j, what, "is null, ${ulf_j_null(j)}") }
    if c == 110u8 && ulf_j_word(mut j, "null") { ulf_j_stop(j, what, "is null, ${ulf_j_null(j)}") }
    if c == 0u8 || c == 44u8 || c == 58u8 || c == 93u8 || c == 125u8 { ulf_j_bad(j) }
    ulf_j_fit(j, what, "must be $kind")
}
fn ulf_j_null(j: UlfJson) -> str {
    if j.u == 0i64 { "so its type must be written like 'str | None'" } else { if j.u == 1i64 { "so its type must be written like 'string | null'" } else { "so its type must be written like 'string?'" } }
}
fn ulf_j_word(mut j: UlfJson, w: str) -> bool {
    if j.at + w.len() > j.s.len() { return false }
    let i: u64 = 0u64
    while i < w.len() {
        if j.s.byte(j.at + i) != w.byte(i) { return false }
        i = i + 1u64
    }
    j.at = j.at + w.len()
    true
}
fn ulf_j_end(mut j: UlfJson) needs { std.sys.Stdio } {
    ulf_j_ws(mut j)
    if j.at < j.s.len() { ulf_j_bad(j) }
}
fn ulf_j_hex(mut j: UlfJson) -> u32 needs { std.sys.Stdio } {
    let v: u32 = 0u32
    let k: i64 = 0i64
    while k < 4i64 {
        let b: u8 = ulf_j_look(j)
        let d: u8 = if b >= 48u8 && b <= 57u8 { b - 48u8 } else { if b >= 97u8 && b <= 102u8 { b - 87u8 } else { if b >= 65u8 && b <= 70u8 { b - 55u8 } else { 99u8 } } }
        if d == 99u8 { ulf_j_bad(j) }
        v = v * 16u32 + d.to_u32()
        j.at = j.at + 1u64
        k = k + 1i64
    }
    v
}
/// The rest of a text, behind its first quote.
fn ulf_j_rest(mut j: UlfJson) -> str needs { std.sys.Stdio } {
    let out: str = ""
    let from: u64 = j.at
    while true {
        if j.at >= j.s.len() { ulf_j_bad(j) }
        let b: u8 = j.s.byte(j.at)
        if b < 32u8 { ulf_j_bad(j) }
        if b == 34u8 {
            j.at = j.at + 1u64
            if out.len() == 0u64 { return ulf_part(j.s, from, j.at - 1u64) }
            out.push(j.s[from..j.at - 1u64])
            return out
        }
        if b != 92u8 {
            j.at = j.at + 1u64
            continue
        }
        out.push(j.s[from..j.at])
        j.at = j.at + 1u64
        let c: u8 = ulf_j_look(j)
        j.at = j.at + 1u64
        if c == 34u8 { out.push("\"") } else { if c == 92u8 { out.push("\\") } else { if c == 47u8 { out.push("/") } else {
        if c == 110u8 { out.push("\n") } else { if c == 116u8 { out.push("\t") } else { if c == 114u8 { out.push("\r") } else {
        if c == 98u8 { out.push(ulf_chr(8u32)) } else { if c == 102u8 { out.push(ulf_chr(12u32)) } else { if c == 117u8 {
            let v: u32 = ulf_j_hex(mut j)
            if v >= 55296u32 && v < 57344u32 {
                let two: bool = v < 56320u32 && ulf_j_word(mut j, "\\u")
                let low: u32 = if two { ulf_j_hex(mut j) } else { 0u32 }
                if low < 56320u32 || low > 57343u32 {
                    if j.u == 3i64 { ulf_j_raise(j, "a text in this JSON has half a character") }
                    ulf_stop(j.line, "this JSON does not fit: a text has half a character (at byte ${j.at + 1u64} of the text)")
                }
                v = 65536u32 + (v - 55296u32) * 1024u32 + (low - 56320u32)
            }
            out.push(ulf_chr(v))
        } else {
            j.at = j.at - 1u64
            ulf_j_bad(j)
        } } } } } } } } }
        from = j.at
    }
    out
}
fn ulf_j_str(mut j: UlfJson, what: str) -> str needs { std.sys.Stdio } {
    ulf_j_open(mut j, 34u8, what, "text")
    ulf_j_rest(mut j)
}
fn ulf_j_char(mut j: UlfJson, what: str) -> u16 needs { std.sys.Stdio } {
    let s: str = ulf_j_str(mut j, what)
    if ulf_s_len(s, 3i64) != 1i64 { ulf_j_fit(j, what, "must be one character") }
    ulf_s_unit(s, 0i64, 3i64)
}
fn ulf_j_bool(mut j: UlfJson, what: str) -> bool needs { std.sys.Stdio } {
    ulf_j_ws(mut j)
    if ulf_j_word(mut j, "true") { return true }
    if ulf_j_word(mut j, "false") { return false }
    ulf_j_wrong(mut j, what, "true or false")
    false
}
fn ulf_j_digits(mut j: UlfJson) needs { std.sys.Stdio } {
    if !ulf_digit(ulf_j_look(j)) { ulf_j_bad(j) }
    while ulf_digit(ulf_j_look(j)) { j.at = j.at + 1u64 }
}
/// Moves over a number, and says if it is written as a whole number.
fn ulf_j_number(mut j: UlfJson) -> bool needs { std.sys.Stdio } {
    if ulf_j_look(j) == 45u8 { j.at = j.at + 1u64 }
    if ulf_j_look(j) == 48u8 { j.at = j.at + 1u64 } else { ulf_j_digits(mut j) }
    if ulf_digit(ulf_j_look(j)) { ulf_j_bad(j) }
    let whole: bool = true
    if ulf_j_look(j) == 46u8 {
        whole = false
        j.at = j.at + 1u64
        ulf_j_digits(mut j)
    }
    if ulf_j_look(j) == 101u8 || ulf_j_look(j) == 69u8 {
        whole = false
        j.at = j.at + 1u64
        if ulf_j_look(j) == 43u8 || ulf_j_look(j) == 45u8 { j.at = j.at + 1u64 }
        ulf_j_digits(mut j)
    }
    whole
}
fn ulf_j_isnum(mut j: UlfJson, what: str, kind: str) needs { std.sys.Stdio } {
    ulf_j_ws(mut j)
    let b: u8 = ulf_j_look(j)
    if b != 45u8 && !ulf_digit(b) { ulf_j_wrong(mut j, what, kind) }
}
fn ulf_j_int(mut j: UlfJson, what: str, low: i64, high: i64) -> i64 needs { std.sys.Stdio } {
    ulf_j_isnum(mut j, what, "a whole number")
    let from: u64 = j.at
    let whole: bool = ulf_j_number(mut j)
    let token: str = ulf_part(j.s, from, j.at)
    let good: bool = whole
    let v: i64 = 0i64
    if whole { v = std.text.parse_i64(token) ?? ulf_j_none(mut good) } else {
        if j.u == 1i64 {  // for JavaScript 1.0 and 1e2 are whole numbers too
            let x: f64 = ulf_s_tofloat(token, 0i64)
            if x >= -9007199254740992.0f64 && x <= 9007199254740992.0f64 {
                v = x.to_i64()
                good = v.to_f64() == x
            }
        }
    }
    if !good { ulf_j_fit(j, what, if whole { "is too big" } else { "must be a whole number" }) }
    if j.u == 1i64 && (v > 9007199254740992i64 || v < -9007199254740992i64) { ulf_j_stop(j, what, "is too big for JavaScript to hold exactly") }
    let minus: bool = v == 0i64 && token.byte(0u64) == 45u8
    if minus && j.u == 1i64 { ulf_j_stop(j, what, "is minus zero, which a JavaScript number keeps and a whole number here cannot") }
    if v < low || v > high || (minus && low == 0i64) { ulf_j_fit(j, what, "must be between $low and $high") }
    v
}
fn ulf_j_none(mut good: bool) -> i64 { good = false
    0i64 }
fn ulf_j_unone(mut good: bool) -> u64 { good = false
    0u64 }
fn ulf_j_u64(mut j: UlfJson, what: str) -> u64 needs { std.sys.Stdio } {
    ulf_j_isnum(mut j, what, "a whole number")
    let from: u64 = j.at
    let good: bool = ulf_j_number(mut j)
    let v: u64 = if good { std.text.parse_u64(ulf_part(j.s, from, j.at)) ?? ulf_j_unone(mut good) } else { 0u64 }
    if !good { ulf_j_fit(j, what, "must be a whole number from 0 to 18446744073709551615") }
    v
}
fn ulf_j_f64(mut j: UlfJson, what: str) -> f64 needs { std.sys.Stdio } {
    ulf_j_ws(mut j)
    if j.u == 0i64 {
        if ulf_j_word(mut j, "NaN") { return ulf_zero() / ulf_zero() }
        if ulf_j_word(mut j, "Infinity") { return 1.0f64 / ulf_zero() }
        if ulf_j_word(mut j, "-Infinity") { return -1.0f64 / ulf_zero() }
    }
    ulf_j_isnum(mut j, what, "a number")
    let from: u64 = j.at
    if ulf_j_number(mut j) && j.u == 0i64 && !j.floats {
        ulf_j_stop(j, what, "is written without a decimal point, so Python makes it an int, not a float; json.loads(text, parse_int=float) makes every number a float")
    }
    let x: f64 = ulf_s_tofloat(ulf_part(j.s, from, j.at), 0i64)
    if x - x != 0.0f64 { ulf_j_stop(j, what, "is too big") }
    x
}
/// Moves over a value that the program does not ask for. It must still be correct JSON.
fn ulf_j_skip(mut j: UlfJson, depth: i64) needs { std.sys.Stdio } {
    if depth > (if j.u == 3i64 { 50i64 } else { 500i64 }) { ulf_stop(j.line, "this JSON is nested too deeply") }
    ulf_j_ws(mut j)
    let b: u8 = ulf_j_look(j)
    if b == 34u8 {
        j.at = j.at + 1u64
        let _ = ulf_j_rest(mut j)
    } else { if b == 45u8 || ulf_digit(b) {
        if !(j.u == 0i64 && ulf_j_word(mut j, "-Infinity")) { let _ = ulf_j_number(mut j) }
    } else { if b == 91u8 || b == 123u8 {
        j.at = j.at + 1u64
        let end: u8 = b + 2u8
        let more: bool = !ulf_j_eat(mut j, end)
        while more {
            if b == 123u8 {
                ulf_j_need(mut j, 34u8)
                let _ = ulf_j_rest(mut j)
                ulf_j_need(mut j, 58u8)
            }
            ulf_j_skip(mut j, depth + 1i64)
            more = ulf_j_more(mut j, end)
        }
    } else { if !(ulf_j_word(mut j, "true") || ulf_j_word(mut j, "false") || ulf_j_word(mut j, "null") || (j.u == 0i64 && (ulf_j_word(mut j, "NaN") || ulf_j_word(mut j, "Infinity")))) {
        ulf_j_bad(j)
    } } } }
}
/// Behind an item: a comma means that there is another one.
fn ulf_j_more(mut j: UlfJson, end: u8) -> bool needs { std.sys.Stdio } {
    if ulf_j_eat(mut j, 44u8) { return true }
    ulf_j_need(mut j, end)
    false
}
fn ulf_j_key(mut j: UlfJson) -> str needs { std.sys.Stdio } {
    ulf_j_need(mut j, 34u8)
    let k: str = ulf_j_rest(mut j)
    ulf_j_need(mut j, 58u8)
    k
}

struct UlfOut { s: str, u: i64, ascii: bool, indent: i64, depth: i64, line: i64 }
fn ulf_o_line(mut o: UlfOut) {
    if o.indent < 0i64 { return }
    o.s.push("\n")
    let n: i64 = o.indent * o.depth
    while n > 0i64 { o.s.push(" ")
        n = n - 1i64 }
}
fn ulf_o_open(mut o: UlfOut, b: str) { o.s.push(b)
    o.depth = o.depth + 1i64 }
fn ulf_o_item(mut o: UlfOut, first: bool) {
    if !first { o.s.push(if o.u == 0i64 && o.indent < 0i64 { ", " } else { "," }) }
    ulf_o_line(mut o)
}
fn ulf_o_close(mut o: UlfOut, b: str, any: bool) {
    o.depth = o.depth - 1i64
    if any { ulf_o_line(mut o) }
    o.s.push(b)
}
fn ulf_o_key(mut o: UlfOut, k: str) {
    ulf_o_str(mut o, k)
    o.s.push(if o.u == 0i64 || o.indent >= 0i64 { ": " } else { ":" })
}
fn ulf_o_hex(mut o: UlfOut, v: u32) {
    let digits: str = if o.u == 3i64 { "0123456789ABCDEF" } else { "0123456789abcdef" }
    o.s.push("\\u")
    let shift: u32 = 4096u32
    while shift > 0u32 {
        let d: u64 = ((v / shift) % 16u32).to_u64()
        o.s.push(digits[d..d + 1u64])
        shift = shift / 16u32
    }
}
fn ulf_o_plain(o: UlfOut, b: u8) -> bool {
    if b < 32u8 || b == 34u8 || b == 92u8 { return false }
    if b < 127u8 { return o.u != 3i64 || (b != 38u8 && b != 39u8 && b != 43u8 && b != 60u8 && b != 62u8 && b != 96u8) }
    !o.ascii
}
fn ulf_o_str(mut o: UlfOut, s: str) {
    o.s.push("\"")
    let from: u64 = 0u64
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        if ulf_o_plain(o, b) {
            i = i + 1u64
            continue
        }
        o.s.push(s[from..i])
        if b == 34u8 && o.u != 3i64 { o.s.push("\\\"") } else { if b == 92u8 { o.s.push("\\\\") } else { if b == 10u8 { o.s.push("\\n") } else {
        if b == 13u8 { o.s.push("\\r") } else { if b == 9u8 { o.s.push("\\t") } else { if b == 8u8 { o.s.push("\\b") } else { if b == 12u8 { o.s.push("\\f") } else {
        if b < 128u8 { ulf_o_hex(mut o, b.to_u32()) } else {
            let n: u64 = ulf_size(b)
            let v: u32 = b.to_u32() % (if n == 2u64 { 32u32 } else { if n == 3u64 { 16u32 } else { 8u32 } })
            let k: u64 = 1u64
            while k < n { v = v * 64u32 + (s.byte(i + k).to_u32() - 128u32)
                k = k + 1u64 }
            if v > 65535u32 {
                ulf_o_hex(mut o, 55296u32 + (v - 65536u32) / 1024u32)
                ulf_o_hex(mut o, 56320u32 + (v - 65536u32) % 1024u32)
            } else { ulf_o_hex(mut o, v) }
            i = i + n - 1u64
        } } } } } } } }
        i = i + 1u64
        from = i
    }
    o.s.push(s[from..s.len()])
    o.s.push("\"")
}
fn ulf_o_csfloat(mut o: UlfOut, x: f64, shown: str) needs { std.sys.Stdio } {
    if x - x != 0.0f64 { ulf_raise(o.line, K(csharp.ArgumentException), "JSON has no way to write this number (infinity, or not a number)", "JSON has no way to write this number (infinity, or not a number)") }
    o.s.push(shown)
}
fn ulf_o_float(mut o: UlfOut, x: f64, shown: str) {
    if x - x == 0.0f64 { o.s.push(shown) } else {
        o.s.push(if o.u == 1i64 { "null" } else { if x != x { "NaN" } else { if x > 0.0f64 { "Infinity" } else { "-Infinity" } } })
    }
}
fn ulf_o_odd(o: UlfOut, odd: bool, name: str) needs { std.sys.Stdio } {
    if odd { ulf_stop(o.line, "this $name came from JSON with extra fields, or with its fields in another order. The real language would write those too, and ulf did not keep them. Build a new $name with the fields you want") }
}
/// JavaScript puts keys that look like list positions first, in the order of the numbers.
fn ulf_o_position(k: str) -> i64 {
    if k.len() == 0u64 || k.len() > 10u64 || (k.byte(0u64) == 48u8 && k.len() > 1u64) { return -1i64 }
    let v: i64 = 0i64
    let i: u64 = 0u64
    while i < k.len() {
        if !ulf_digit(k.byte(i)) { return -1i64 }
        v = v * 10i64 + (k.byte(i) - 48u8).to_i64()
        i = i + 1u64
    }
    if v < 4294967295i64 { v } else { -1i64 }
}
fn ulf_o_order(names: Vec<str>) -> Vec<u64> {
    let found: Vec<i64> = []
    let rest: Vec<u64> = []
    let at: Map<i64, u64> = Map.new<i64, u64>()
    let i: u64 = 0u64
    while i < names.len() {
        let p: i64 = ulf_o_position(names[i])
        if p < 0i64 { rest.push(i) } else {
            found.push(p)
            at.insert(p, i)
        }
        i = i + 1u64
    }
    found.sort()
    let out: Vec<u64> = []
    i = 0u64
    while i < found.len() { out.push(at.get_cloned(found[i]) ?? 0u64)
        i = i + 1u64 }
    i = 0u64
    while i < rest.len() { out.push(rest[i])
        i = i + 1u64 }
    out
}
'''


class Json:
    """Writes one Blood function for every type that is read or written, and one for every place that writes JSON."""
    def __init__(self, emit, blood_type, zero, text):
        self.e, self.blood_type, self.zero, self.text = emit, blood_type, zero, text
        self.ids, self.out, self.notes = {}, [], {}

    def name(self, *key):
        new = key not in self.ids
        self.ids.setdefault(key, len(self.ids))
        return self.ids[key], new

    def label(self, core, f):
        """What JSON calls this field, for use inside Blood text."""
        return self.text(self.e.labels.get(core, {}).get(f, f))

    # ---- reading

    def reader(self, x):
        """The name of the function that reads a whole text as this type."""
        fill = tuple(sorted(x.fill)) if x.fill else ()
        n, new = self.name("text", x.ty, x.lang, x.strict)
        if new:
            t = self.blood_type(x.ty)
            self.out.append(f"fn ulf_jr{n}(s: str, u: i64, line: i64, floats: bool) -> {t} needs {{ std.sys.Stdio }} {{\n    let j: UlfJson = ulf_j_new(s, u, line, floats)\n"
                            f"    let v: {t} = {self.read(x.ty, x, self.text('the value'))}\n    ulf_j_end(mut j)\n    v\n}}")
        return f"ulf_jr{n}"

    def read(self, ty, x, what):
        """An expression that reads one value of this type. what: Blood text that names it in messages."""
        w = f'"{what}"'
        if ty in INTS and ty != "u64":
            lo, hi = (f"({v}i64)" if v < 0 and v != INTS["i64"][0] else "(-9223372036854775807i64 - 1i64)" if v < 0 else f"{v}i64" for v in INTS[ty])
            return f"ulf_j_int(mut j, {w}, {lo}, {hi})" + ("" if ty == "i64" else f".to_{ty}()")
        if ty in ("u64", "f64", "bool", "str", "char"):
            return f"ulf_j_{ty}(mut j, {w})"
        n, new = self.name("read", ty, x.lang, x.strict)
        if new:
            t, cs = self.blood_type(ty), "true" if x.lang == 3 else "false"
            head = f"fn ulf_jv{n}(mut j: UlfJson, what: str) -> {t} needs {{ std.sys.Stdio }} {{\n"
            if ty.startswith("list"):
                body = (f'    ulf_j_open(mut j, 91u8, what, "a list")\n    let out: {t} = {self.zero(ty)}\n    let more: bool = !ulf_j_eat(mut j, 93u8)\n'
                        f"    while more {{\n        out.push({self.read(ty[5:-1], x, '$what: an item')})\n        more = ulf_j_more(mut j, 93u8)\n    }}\n    out\n}}")
            elif ty.startswith("dict"):
                k, el = parts(ty)
                key = "k" if k == "str" else f"ulf_jk{n}(j, k)"
                body = (f'    ulf_j_open(mut j, 123u8, what, "an object")\n    let out: {t} = {self.zero(ty)}\n    let more: bool = !ulf_j_eat(mut j, 125u8)\n'
                        f"    while more {{\n        let k: str = ulf_j_key(mut j)\n        let key: {self.blood_type(k)} = {key}\n"
                        f"        let v: {self.blood_type(el)} = {self.read(el, x, '$what: a value')}\n        ulf_d_set(mut out, key, v, {cs})\n        more = ulf_j_more(mut j, 125u8)\n    }}\n")
                if x.lang == 1:
                    body += (f"    let names: Vec<str> = ulf_d_keys(out)\n    let order: Vec<u64> = ulf_o_order(names)\n    let sorted: {t} = {self.zero(ty)}\n    let i: u64 = 0u64\n"
                             "    while i < order.len() {\n        ulf_d_set(mut sorted, names[order[i]].clone(), ulf_d_get(out, names[order[i]]), false)\n        i = i + 1u64\n    }\n    sorted\n}")
                else:
                    body += "    out\n}"
                if k != "str":
                    lo, hi = ("0i64", "0i64") if k == "u64" else (f"{INTS[k][0]}i64" if INTS[k][0] > INTS["i64"][0] else "(-9223372036854775807i64 - 1i64)", f"{INTS[k][1]}i64")
                    parse = "std.text.parse_u64(k) ?? ulf_j_unone(mut good)" if k == "u64" else "std.text.parse_i64(k) ?? ulf_j_none(mut good)"
                    kind = "u64" if k == "u64" else "i64"
                    limit = "" if k == "u64" else f" && v >= {lo} && v <= {hi}"
                    self.out.append(f"fn ulf_jk{n}(j: UlfJson, k: str) -> {k} needs {{ std.sys.Stdio }} {{\n    let good: bool = true\n    let v: {kind} = {parse}\n"
                                    f'    if !(good && "$v" == k{limit}) {{ ulf_j_stop(j, "the key \'$k\'", "must be a whole number that fits") }}\n    v{"" if k == kind else f".to_{k}()"}\n}}')
            elif is_opt(ty):
                body = ('    ulf_j_ws(mut j)\n    if ulf_j_word(mut j, "null") { ' + ('ulf_j_stop(j, what, "is null, but its type says that it is missing instead (write: x?: string)")' if ty[10] == "1" else f"return {self.zero(ty, self.e.types)}") +
                        f" }}\n    S_{ty[4:]} {{ f_{HAS}: true, f_{VALUE}: {self.read(held(ty), x, '$what')} }}\n}}")
            else:
                body = self.read_struct(ty, x, n)
            self.out.append(head + body)
        return f"ulf_jv{n}(mut j, {w})"

    def read_struct(self, ty, x, n):
        core = ty[4:]
        name = self.text(re.sub(r"__m\d+", "", core))
        fields = [(f, t) for f, t in self.e.types[core] if f != ODD]
        odd = len(fields) < len(self.e.types[core])
        out = '    ulf_j_open(mut j, 123u8, what, "an object")\n    let odd: bool = false\n    let count: u64 = 0u64\n'
        for i, (f, t) in enumerate(fields):
            out += f"    let v{i}: {self.blood_type(t)} = {self.zero(t, self.e.types)}\n    let h{i}: bool = false\n"
        out += "    let more: bool = !ulf_j_eat(mut j, 125u8)\n    while more {\n        let k: str = ulf_j_key(mut j)\n        "
        for i, (f, t) in enumerate(fields):
            label = self.label(core, f)
            out += (f'if k == "{label}" {{\n            v{i} = {self.read(t, x, name + "." + label)}\n            if !h{i} {{\n                if count > {i}u64 {{ odd = true }}\n'
                    f"                count = {i + 1}u64\n                h{i} = true\n            }}\n        }} else {{ ")
        other = f'ulf_j_args(j, "{name}", "got an unexpected keyword argument \'$k\'", "has no field \'$k\'")' if x.strict else "odd = true\n            ulf_j_skip(mut j, 1i64)"
        out += other + " }" * (len(fields)) + "\n        more = ulf_j_more(mut j, 125u8)\n    }\n"
        fill = x.fill.get(core, {})
        for i, (f, t) in enumerate(fields):
            if t[:11] == "rec:opt__h1":  # x?: T
                continue
            if fill.get(f) is None:
                label = self.label(core, f)
                stop = f'ulf_j_args(j, "{name}", "missing 1 required positional argument: \'{label}\'", ' if x.strict else f'ulf_j_{"fit" if f in x.must.get(core, ()) else "stop"}(j, "{name}", '
                out += f'    if !h{i} {{ {stop}"needs a value for \'{label}\'") }}\n'
            else:
                out += f"    if !h{i} {{ v{i} = {self.e.owned(fill[f])} }}\n"
        return out + f"    S_{core} {{ " + ", ".join([f"f_{f}: v{i}" for i, (f, t) in enumerate(fields)] + ([f"f_{ODD}: odd"] if odd else [])) + " }\n}"

    # ---- writing

    def writer(self, x):
        n, new = self.name("shape", repr(x.shape), tuple(a.ty for a in x.a), x.lang, x.ascii, x.indent)
        if new:
            sig = "".join(f"a{i}: {self.blood_type(a.ty)}, " for i, a in enumerate(x.a))
            self.out.append(f"fn ulf_jw{n}({sig}line: i64) -> str needs {{ std.sys.Stdio }} {{\n    let o: UlfOut = UlfOut {{ s: \"\", u: {x.lang}i64, ascii: {'true' if x.ascii else 'false'}, "
                            f"indent: {f'(-1i64)' if x.indent is None else f'{x.indent}i64'}, depth: 0i64, line: line }}\n" + self.shape(x.shape, x) + "    o.s\n}")
        return f"ulf_jw{n}"

    def shape(self, s, x):
        if s[0] == "null":
            return '    o.s.push("null")\n'
        if s[0] == "val":
            return f"    {self.write(s[2], f'a{s[1]}', x)}\n"
        a, b = "{}" if s[0] == "obj" else "[]"
        out = f'    ulf_o_open(mut o, "{a}")\n'
        for i, item in enumerate(s[1]):
            out += f"    ulf_o_item(mut o, {'false' if i else 'true'})\n"
            if s[0] == "obj":
                out += f'    ulf_o_key(mut o, "{self.text(item[0])}")\n'
            out += self.shape(item[1] if s[0] == "obj" else item, x)
        return out + f'    ulf_o_close(mut o, "{b}", {"true" if s[1] else "false"})\n'

    def write(self, ty, v, x):
        """A statement that writes the value v."""
        if ty in INTS:
            return f'o.s.push("${{{v}}}")'
        if ty == "bool":
            return f"o.s.push(ulf_low({v}))"
        if ty == "str":
            return f"ulf_o_str(mut o, {v})"
        if ty == "char":
            return f"ulf_o_str(mut o, ulf_char({v}))"
        if ty in FLOATS:
            code = {0: 0, 1: 1}.get(x.lang, 3 if ty == "f64" else 4)
            return f'ulf_o_{"cs" if x.lang == 3 else ""}float(mut o, {v}{"" if ty == "f64" else ".to_f64()"}, ulf_float("${{{v}}}", {code}i64))'
        n, new = self.name("write", ty, x.lang)
        if new:
            head = f"fn ulf_jp{n}(v: {self.blood_type(ty)}, mut o: UlfOut) needs {{ std.sys.Stdio }} {{\n"
            if ty.startswith("list"):
                body = (f'    ulf_o_open(mut o, "[")\n    let i: u64 = 0u64\n    while i < v.len() {{\n        ulf_o_item(mut o, i == 0u64)\n        {self.write(ty[5:-1], "v[i]", x)}\n'
                        '        i = i + 1u64\n    }\n    ulf_o_close(mut o, "]", v.len() > 0u64)\n}')
            elif ty.startswith("dict"):
                k, el = parts(ty)
                body = ('    ulf_o_open(mut o, "{")\n    let slots: Vec<i64> = ulf_d_slots(v)\n    let names: Vec<str> = []\n    let i: u64 = 0u64\n'
                        f'    while i < slots.len() {{\n        names.push({"v.keys[slots[i].to_u64()].clone()" if k == "str" else chr(34) + "${v.keys[slots[i].to_u64()]}" + chr(34)})\n        i = i + 1u64\n    }}\n'
                        + ("    let order: Vec<u64> = ulf_o_order(names)\n" if x.lang == 1 else "") +
                        f"    i = 0u64\n    while i < slots.len() {{\n        let at: u64 = {'order[i]' if x.lang == 1 else 'i'}\n        ulf_o_item(mut o, i == 0u64)\n        ulf_o_key(mut o, names[at])\n"
                        f"        {self.write(el, 'v.vals[slots[at].to_u64()]', x)}\n        i = i + 1u64\n    }}\n    ulf_o_close(mut o, \"}}\", slots.len() > 0u64)\n}}")
            elif is_opt(ty):
                body = f"    if !v.f_{HAS} {{ o.s.push(\"null\")\n        return }}\n    {self.write(held(ty), f'v.f_{VALUE}', x)}\n}}"
            else:
                name, body = self.text(re.sub(r"__m\d+", "", ty[4:])), ""
                fields = self.e.types[ty[4:]]
                if any(f == ODD for f, _ in fields):
                    body = f'    ulf_o_odd(o, v.f_{ODD}, "{name}")\n'
                body += '    ulf_o_open(mut o, "{")\n'
                skips = any(t[:11] == "rec:opt__h1" for _, t in fields)  # JavaScript leaves out what is undefined
                body += "    let first: bool = true\n" if skips else ""
                for i, (f, t) in enumerate(f for f in fields if f[0] != ODD):
                    at, first = f"v.f_{f}", "first" if skips else "false" if i else "true"
                    if t[:11] == "rec:opt__h1":
                        body, t, at, end = body + f"    if {at}.f_{HAS} {{\n", held(t), f"{at}.f_{VALUE}", "    }\n"
                    else:
                        end = ""
                    body += f'    ulf_o_item(mut o, {first})\n    ulf_o_key(mut o, "{self.label(ty[4:], f)}")\n    {self.write(t, at, x)}\n' + ("    first = false\n" if skips else "") + end
                body += f'    ulf_o_close(mut o, "}}", {"!first" if skips else "true"})\n}}'
            self.out.append(head + body)
        return f"ulf_jp{n}({v}, mut o)"
