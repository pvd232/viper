"""Check journal math boundaries for Markdown renderers; run with python -m viper.markdown_math PATH."""

import argparse
import re
from pathlib import Path

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
_CHAT_MATH = re.compile(r"(?<!\\)\\[()\[\]]")
_GITHUB_MACRO = re.compile(r"(?<!\\)\\operatorname\*?\b")
_DOLLAR = re.compile(r"(?<!\\)\$+")


def validate_markdown_math(text: str) -> None:
    """Reject mismatched math delimiters and unsupported GitHub macros outside literal code."""
    fence: str | None = None
    math_fence = False
    display: int | None = None
    for number, line in enumerate(text.splitlines(), 1):
        match = _FENCE.fullmatch(line)
        if fence is not None:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence, math_fence = None, False
                continue
            if not math_fence:
                continue
            if _CHAT_MATH.search(line) or _DOLLAR.search(line):
                raise ValueError(f"line {number}: use bare TeX inside a math fence")
            if _GITHUB_MACRO.search(line):
                raise ValueError(f"line {number}: replace \\operatorname with \\mathrm")
            continue
        if match and display is None:
            fence, math_fence = match[1], match[2].strip() == "math"
            continue
        content = _CODE.sub("", line)
        if _CHAT_MATH.search(content):
            raise ValueError(f"line {number}: use $...$ or $$...$$ in Markdown, not chat delimiters")
        if _GITHUB_MACRO.search(content):
            raise ValueError(f"line {number}: replace \\operatorname with \\mathrm")
        if content.strip() == "$$":
            display = number if display is None else None
            continue
        tokens = tuple(_DOLLAR.finditer(content))
        if display is not None:
            if tokens:
                raise ValueError(f"line {number}: nested dollar delimiter in display math")
            continue
        opened: str | None = None
        for token in tokens:
            delimiter = token[0]
            if delimiter not in ("$", "$$") or (opened is not None and opened != delimiter):
                raise ValueError(f"line {number}: mismatched dollar math delimiter")
            opened = delimiter if opened is None else None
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
