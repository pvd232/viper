"""Check journal Markdown math: python -m viper.markdown_math PATH."""

import argparse
import re
from pathlib import Path

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
_CHAT_MATH = re.compile(r"(?<!\\)\\[()\[\]]")
_GITHUB_MACRO = re.compile(r"(?<!\\)\\operatorname\*?\b")
_DOLLAR = re.compile(r"(?<!\\)\$+")
_PROTECTED_MATH = re.compile(r"(?<![\\$])\$`([^`]+)`\$(?!\$)")
_INLINE_MATH = re.compile(f"{_PROTECTED_MATH.pattern}|{_DOLLAR.pattern}")
_EMPHASIS = re.compile(r"\\.|_+|\*+")


_TEX_TOKEN = re.compile(r"\\[a-zA-Z]+|\\.|[{}]")
_ENVIRONMENT = re.compile(r"(?<!\\)\\(begin|end)\{([^{}]+)\}")


def _validate_tex_structure(text: str, line: int) -> None:
    """Require balanced literal groups and matching environment names in a math span."""
    depth = 0
    for match in _TEX_TOKEN.finditer(text):
        if match[0] == "{":
            depth += 1
        elif match[0] == "}":
            depth -= 1
            if depth < 0:
                raise ValueError(f"line {line}: unexpected closing TeX group")
    if depth:
        raise ValueError(f"line {line}: unclosed TeX group")
    environments: list[str] = []
    for match in _ENVIRONMENT.finditer(text):
        kind, name = match.groups()
        if kind == "begin":
            environments.append(name)
        elif not environments or environments.pop() != name:
            raise ValueError(f"line {line}: mismatched TeX environment {name}")
    if environments:
        raise ValueError(f"line {line}: unclosed TeX environment {environments[-1]}")


def _mask_literal_code(match: re.Match[str]) -> str:
    """Keep GitHub's dollar/backtick math while masking ordinary code spans."""
    start, end = match.span()
    if start > 0 and _PROTECTED_MATH.fullmatch(match.string, start - 1, end + 1):
        return match[0]
    return " " * len(match[0])


def _validate_inline_emphasis(text: str, line: int) -> None:
    """Require protected math where Markdown could consume TeX emphasis marks."""
    for match in _EMPHASIS.finditer(text):
        marker = match[0][0]
        if marker == "\\":
            continue
        before = text[match.start() - 1] if match.start() else "$"
        after = text[match.end()] if match.end() < len(text) else "$"
        if before.isspace() and after.isspace():
            continue
        if marker == "_" and before.isalnum() and after.isalnum():
            continue
        raise ValueError(
            f"line {line}: Markdown-sensitive inline math; "
            "use $`...`$ to protect underscores or asterisks"
        )


def validate_markdown_math(text: str) -> None:
    """Reject malformed Markdown math and unsupported macros outside literal code."""
    fence: str | None = None
    math_fence = False
    display: int | None = None
    math_lines: list[str] = []
    math_start = 0
    for number, line in enumerate(text.splitlines(), 1):
        match = _FENCE.fullmatch(line)
        if fence is not None:
            if (
                match
                and match[1][0] == fence[0]
                and len(match[1]) >= len(fence)
                and not match[2].strip()
            ):
                if math_fence:
                    _validate_tex_structure("\n".join(math_lines), math_start)
                    math_lines.clear()
                fence, math_fence = None, False
                continue
            if not math_fence:
                continue
            if _CHAT_MATH.search(line) or _DOLLAR.search(line):
                raise ValueError(f"line {number}: use bare TeX inside a math fence")
            if _GITHUB_MACRO.search(line):
                raise ValueError(f"line {number}: replace \\operatorname with \\mathrm")
            math_lines.append(line)
            continue
        if match and display is None:
            fence, math_fence = match[1], match[2].strip() == "math"
            math_start = number
            continue
        content = _CODE.sub(_mask_literal_code, line)
        if _CHAT_MATH.search(content):
            raise ValueError(
                f"line {number}: use $...$ or $$...$$ in Markdown, not chat delimiters"
            )
        if _GITHUB_MACRO.search(content):
            raise ValueError(f"line {number}: replace \\operatorname with \\mathrm")
        if content.strip() == "$$":
            if display is None:
                display = number
            else:
                _validate_tex_structure("\n".join(math_lines), display)
                math_lines.clear()
                display = None
            continue
        tokens = tuple(_INLINE_MATH.finditer(content))
        if display is not None:
            if tokens:
                raise ValueError(
                    f"line {number}: nested dollar delimiter in display math"
                )
            math_lines.append(content)
            continue
        opened: str | None = None
        span_start = 0
        for token in tokens:
            protected = token[1]
            if protected is not None:
                if opened is not None or _DOLLAR.search(protected):
                    raise ValueError(
                        f"line {number}: nested dollar delimiter in protected math"
                    )
                _validate_tex_structure(protected, number)
                continue
            delimiter = token[0]
            if delimiter not in ("$", "$$") or (
                opened is not None and opened != delimiter
            ):
                raise ValueError(f"line {number}: mismatched dollar math delimiter")
            if opened is None:
                opened = delimiter
                span_start = token.end()
            else:
                span = content[span_start : token.start()]
                _validate_tex_structure(span, number)
                if opened == "$":
                    _validate_inline_emphasis(span, number)
                opened = None
        if opened is not None:
            raise ValueError(f"line {number}: unbalanced dollar math delimiter")
    if display is not None:
        raise ValueError(f"line {display}: unclosed display math")
    if math_fence:
        raise ValueError("unclosed math fence")


def main() -> int:
    """Check every supplied Markdown file; report a file and line on failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    failed = False
    for path in args.paths:
        try:
            validate_markdown_math(path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as error:
            print(f"{path}: {error}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
