"""hekak: wal watch.

Splits SQL into statements (respecting strings and comments) and flags
problems: ``= NULL`` comparisons and a journal_mode other than WAL are
``warn``; a missing final semicolon or backtick/bracket quoting is ``fix``.

>>> [s for s, _ in split_statements("select 'a;b'; -- x;\\nselect 2")]
["select 'a;b'", 'select 2']
>>> check("select * from t where a = NULL;")[0]
'warn'
>>> check("PRAGMA journal_mode = DELETE;")[0]
'warn'
>>> check("PRAGMA journal_mode = wal;")[0]
'ok'
>>> check("select `a` from [t];")
('fix', 'select "a" from "t";')
>>> check("select 1", terminated=False)
('fix', 'select 1;')
>>> check("select 1;")
('ok', 'select 1;')
>>> check("select 'x = NULL';")[0]
'ok'
>>> import tempfile, os
>>> p = os.path.join(tempfile.mkdtemp(), "q.sql")
>>> _ = open(p, "w").write("select 1;\\nselect a from t where b = NULL;\\nselect `c` from t")
>>> run([p])
hekak: statement 1: ok - select 1
hekak: statement 2: warn - select a from t where b = NULL
hekak: statement 3: fix - select `c` from t
1
>>> run(["--fix", "--quiet", p])
1
>>> print(open(p + ".fixed").read(), end="")
select 1;
select a from t where b = NULL;
select "c" from t;
>>> run(["--max", "1", p])
hekak: statement 1: ok - select 1
0
>>> run([])
2
"""
import re
import sys

VERSION = "0.3.6"
USAGE = "usage: hekak [--quiet] [--max N] [--strict] [--fix] FILE"
TOKEN = re.compile(r"'(?:[^']|'')*'?|\"(?:[^\"]|\"\")*\"?|`[^`]*`?|--[^\n]*|/\*.*?(?:\*/|$)|[^'\"`\-/]+|.", re.S)


def split_statements(text):
    """Return [(statement_text, terminated)]; leading comments and comment-only fragments are dropped."""
    out, cur = [], ""
    for m in TOKEN.finditer(text):
        t = m.group()
        if t == ";":
            out.append((cur.strip(), True))
            cur = ""
        elif ";" in t and t[0] not in "'\"`-/":
            parts = t.split(";")
            for part in parts[:-1]:
                out.append(((cur + part).strip(), True))
                cur = ""
            cur = parts[-1]
        else:
            cur += t
    out.append((cur.strip(), False))
    lead = re.compile(r"\A(?:\s+|--[^\n]*|/\*.*?\*/)+", re.S)
    out = [(lead.sub("", s), term) for s, term in out]
    return [(s, term) for s, term in out if s]


def _code_only(stmt):
    """Statement with strings, quoted names and comments blanked out."""
    return "".join(
        " " if t[0] in "'\"`-/" and len(t) > 1 else t for t in (m.group() for m in TOKEN.finditer(stmt))
    )


def check(stmt, terminated=True):
    """Return (status, fixed_statement) for one statement."""
    if stmt.endswith(";"):
        stmt = stmt[:-1].rstrip()
    code = _code_only(stmt)
    if re.search(r"(=|<>|!=)\s*NULL\b|\bNULL\s*(=|<>|!=)", code, re.I):
        return "warn", stmt + ";"
    m = re.search(r"\bPRAGMA\s+journal_mode\s*=\s*(\w+)", code, re.I)
    if m and m.group(1).lower() != "wal":
        return "warn", stmt + ";"
    fixed = re.sub(r"`([^`]*)`", r'"\1"', stmt)
    fixed = re.sub(r"(?<![\w)\]])\[([A-Za-z_][\w ]*)\]", r'"\1"', fixed)
    return ("ok" if fixed == stmt and terminated else "fix"), fixed + ";"


def run(argv):
    """Check the inputs named in argv and return an exit code."""
    quiet = strict = fix = False
    limit = None
    paths = []
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--quiet":
            quiet = True
        elif a == "--strict":
            strict = True
        elif a == "--fix":
            fix = True
        elif a == "--max":
            try:
                limit = int(args.pop(0))
                assert limit > 0
            except (IndexError, ValueError, AssertionError):
                print("hekak: --max needs a positive integer", file=sys.stderr)
                return 2
        elif a.startswith("-") and a != "-":
            print("hekak: unknown flag " + a, file=sys.stderr)
            return 2
        else:
            paths.append(a)
    if len(paths) != 1:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        text = sys.stdin.read() if paths[0] == "-" else open(paths[0], encoding="utf-8").read()
    except (OSError, UnicodeDecodeError) as exc:
        print("hekak: cannot read input: %s" % exc, file=sys.stderr)
        return 2
    bad = 0
    fixed = []
    for n, (stmt, term) in enumerate(split_statements(text), 1):
        if limit is not None and n > limit:
            break
        status, new = check(stmt, term)
        fixed.append(new)
        if status != "ok":
            bad += 1
        if not quiet:
            print("hekak: statement %d: %s - %s" % (n, status, " ".join(stmt.split())[:70]))
        if strict and status != "ok":
            break
    if fix and paths[0] != "-":
        with open(paths[0] + ".fixed", "w", encoding="utf-8") as out:
            out.write("".join(f + "\n" for f in fixed))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
