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


@pytest.mark.parametrize(
    "text",
    [
        r"$3\epsilon_{\mathrm{dtype}}$",
        r"$B^{(b)}_Q$",
        r"$B^{(b)}_0$ is the intercept; $3\epsilon_{\mathrm{dtype}}$ is the tolerance.",
        r"$x^*$ and $y^*$",
    ],
)
def test_rejects_inline_markdown_emphasis_collisions(text: str) -> None:
    """Require protected syntax for inline TeX that can become Markdown emphasis."""
    with pytest.raises(ValueError, match=r"line 1: Markdown-sensitive inline math"):
        validate_markdown_math(text)


def test_accepts_protected_inline_math_and_literal_code() -> None:
    """Accept GitHub's protected form without losing literal-code isolation."""
    validate_markdown_math(
        r"$`B^{(b)}_0`$ is the intercept; $`3\epsilon_{\mathrm{dtype}}`$ "
        r"is the tolerance. $`B^{(b)}_Q`$, $x_i$, $\text{a\_b}$, $x * y$."
        "\n"
        r"$`x^*`$ and $`\sqrt{\$4}`$ and ``$`\frac{x}{`$``."
        "\n\n"
        "$$\nx_{i}=y^{(b)}_Q\n$$\n\n```math\nx_{i}=y^{(b)}_Q\n```\n"
    )
    validate_markdown_math(r"$`B^{(b)}_Q`$")


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (r"$`\frac{x}{y`$", "TeX"),
        (r"$`\begin{aligned}x\end{matrix}`$", "TeX"),
        (r"$`\operatorname{phase}(x)`$", "operatorname"),
        (r"$`\(x\)`$", "chat delimiters"),
        (r"$`x$y`$", "nested dollar"),
        (r"$`x_{i}`", "unbalanced dollar"),
        ("$$\n$`x_{i}`$\n$$", "nested dollar"),
    ],
)
def test_validates_protected_math_payloads(text: str, error: str) -> None:
    """Apply the existing math checks inside protected inline expressions."""
    with pytest.raises(ValueError, match=error):
        validate_markdown_math(text)
