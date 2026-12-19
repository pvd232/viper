"""Check Markdown math syntax and literal code isolation."""

import pytest

from viper.markdown_math import validate_markdown_math


@pytest.mark.parametrize("text", [r"Let \(x\) be a scalar.", "\\[\nx=1\n\\]", "$x", "$$\nx", "```math\n$x$\n```", r"$\operatorname{phase}(x)$"])
def test_rejects_unrenderable_math(text: str) -> None:
    with pytest.raises(ValueError):
        validate_markdown_math(text)


def test_accepts_markdown_math_and_literal_code() -> None:
    validate_markdown_math("Let $x$ be a scalar.\n\n$$\nx=1\n$$\n\n```math\nx=1\n```\n\n`\\(x\\)`\n```python\ns = '$'\n```\n")
