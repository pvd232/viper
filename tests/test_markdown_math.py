"""Check Markdown math syntax and literal code isolation."""

import pytest

from viper.markdown_math import validate_markdown_math


@pytest.mark.parametrize(
    "text",
    [
        r"Let \(x\) be a scalar.",
        "\\[\nx=1\n\\]",
        "$x",
        "$$\nx",
        "```math\n$x$\n```",
        r"$\operatorname{phase}(x)$",
    ],
)
def test_rejects_unrenderable_math(text: str) -> None:
    """Detect unsupported delimiters and macros."""
    with pytest.raises(ValueError):
        validate_markdown_math(text)


def test_accepts_markdown_math_and_literal_code() -> None:
    """Accept valid math and skip literal code."""
    validate_markdown_math(
        "Let $x$ be a scalar.\n\n$$\nx=1\n$$\n\n```math\nx=1\n```\n\n"
        "`\\(x\\)`\n```python\ns = '$'\n```\n"
    )


@pytest.mark.parametrize(
    "text",
    [
        r"$\frac{x}{y$",
        r"$x}$",
        "$$\n\\begin{aligned}\nx=1\n\\end{matrix}\n$$",
        "```math\n\\frac{1}{2\n```",
    ],
)
def test_rejects_malformed_tex_groups_and_environments(text: str) -> None:
    """Detect mismatched groups and TeX environments."""
    with pytest.raises(ValueError, match="TeX"):
        validate_markdown_math(text)


def test_accepts_multiline_groups_escaped_braces_and_environments() -> None:
    """Accept balanced groups across display lines and escaped delimiters."""
    validate_markdown_math(
        r"$\left\{x\mid x\in\mathbb{R}\right\}$"
        + "\n$$\n\\begin{aligned}\nx &= \\frac{1}{\n2}\n\\end{aligned}\n$$\n"
    )
