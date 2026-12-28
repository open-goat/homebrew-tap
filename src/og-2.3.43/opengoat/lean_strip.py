# THE COMMENTS AND NOTES OF A LEAN FILE, TAKEN OUT BEFORE A HAND-IN (og check --strip-comments, og submit --strip-comments).
# strip_comments is the hub's own stripper (core/cli/imported_defs.mjs stripComments) line for line, never a second rule:
# og/test/strip_comments.test.mjs runs both on the same texts. Pure: text in, text out.


def strip_comments(text):
    """The text with every comment (-- to the line's end, /- ... -/ nested, the doc and module notes /-- -/ and /-! -/ too)
    blanked, its lines kept in place. A -- or /- inside a string literal is no comment."""
    out, depth, s, i, n = [], 0, False, 0, len(text)
    while i < n:
        ch, two = text[i], text[i:i + 2]
        if depth:
            if two == "/-": depth += 1; out.append("  "); i += 1
            elif two == "-/": depth -= 1; out.append("  "); i += 1
            else: out.append("\n" if ch == "\n" else " ")
        elif s:
            out.append(ch)
            if ch == "\\": out.append(text[i + 1] if i + 1 < n else ""); i += 1
            elif ch == '"': s = False
        elif two == "/-": depth = 1; out.append("  "); i += 1
        elif two == "--":
            while i < n and text[i] != "\n": out.append(" "); i += 1
            if i < n: out.append("\n")
        else:
            if ch == '"': s = True
            out.append(ch)
        i += 1
    return "".join(out)


def strip_lean(b):
    """The bytes og hands in under --strip-comments: the file's with its comments and notes blanked (strip_comments), then on
    each line the blanks a comment left at its end removed. Lines stay where they were, so the compiler's line numbers still
    name the agent's own file; a line with no comment, and any byte outside a comment, is kept exactly."""
    text = b.decode("utf-8", "surrogateescape")
    lines, kept = strip_comments(text).split("\n"), text.split("\n")
    for k, ln in enumerate(lines):
        end = len(ln.rstrip())
        if kept[k][end:].strip(): lines[k] = ln[:end]  # what follows the code held a comment: its blanks go
    return "\n".join(lines).encode("utf-8", "surrogateescape")
