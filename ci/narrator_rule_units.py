#!/usr/bin/env python3
"""ORW-1329 (TC-7.5): the text of the front end's narrator rule sections, for ci/narrator_rules.mjs. Standard library only.

argv: the name pattern, the excluded names (comma separated), then files. Prints JSON: [{file, name, start, end, texts}] with start/end as
character offsets of the top-level assignment and texts the decoded string literals inside it."""
import ast
import io
import json
import re
import sys
import tokenize


def decoded(tok: str) -> str:
    try:
        return str(ast.literal_eval(tok))
    except (ValueError, SyntaxError):  # an f-string before Python 3.12 is one token
        return re.sub(r"^[A-Za-z]*(\"\"\"|'''|\"|')|(\"\"\"|'''|\"|')$", "", tok)


def sections(path: str, pattern: "re.Pattern[str]", excluded: set) -> list:
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    starts = [0]
    for line in src.split("\n"):
        starts.append(starts[-1] + len(line) + 1)
    toks = [t for t in tokenize.generate_tokens(io.StringIO(src).readline)
            if t.type == tokenize.STRING or tokenize.tok_name[t.type] == "FSTRING_MIDDLE"]
    out = []
    for node in ast.parse(src).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if not isinstance(target, ast.Name) or target.id in excluded or not pattern.search(target.id):
                continue
            texts = [decoded(t.string) if t.type == tokenize.STRING else t.string
                     for t in toks if node.lineno <= t.start[0] <= node.end_lineno]
            out.append({"file": "", "name": target.id, "start": starts[node.lineno - 1],
                        "end": min(len(src), starts[node.end_lineno]), "texts": texts})
    return out


if __name__ == "__main__":
    name_re, skip = re.compile(sys.argv[1]), set(sys.argv[2].split(","))
    found = []
    for f in sys.argv[3:]:
        for s in sections(f, name_re, skip):
            s["file"] = f
            found.append(s)
    print(json.dumps(found))
