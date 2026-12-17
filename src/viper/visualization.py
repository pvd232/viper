"""Plot the original metric occurrences of a reloaded diagnostic."""

from html import escape

from ._diagnostic import digest
from .diagnostics import DiagnosticRecord
from .evidence import VerificationError

__all__ = ["diagnostic_svg"]


def _rows(record: DiagnosticRecord) -> list[tuple[str, str, float | None]]:
    """Apply Diagnostic.project_iff onto the original measurement, in order."""
    plan, measured, checked = record.plan, record.measurement, record.verification
    if (
        measured.purpose != "measurement"
        or checked.purpose != "verification"
        or measured.execution == checked.execution
        or measured.origin != checked.origin
        or measured.plan != checked.plan
        or measured.plan != digest(plan)
        or checked.source != measured.source
        or measured.source != plan.source
        or len(checked.observations) != len(plan.calls)
        or not plan.calls
        or measured.runtime != plan.runtime
        or checked.runtime != plan.runtime
        or len(measured.observations) != len(plan.calls)
    ):
        raise VerificationError("inconsistent diagnostic execution")
    rows = []
    for i, call in enumerate(plan.calls):
        obs, other = measured.observations[i], checked.observations[i]
        if (
            any(item.ordinal != i or item.field != call.field for item in (obs, other))
            or obs.binding != other.binding
            or tuple((role, key) for role, key, _ in obs.binding) != call.request
        ):
            raise VerificationError("diagnostic field differs from its measurement")
        inputs = "  ·  ".join(f"{role} {key} ({row})" for role, key, row in obs.binding)
        rows.append((obs.field, inputs, obs.outcome.value))
    return rows


def diagnostic_svg(record: DiagnosticRecord) -> str:
    """Render a standalone SVG after diagnostics.reload authenticates the record.

    Each dot uses the observed range of finite scores. The printed values retain
    binary64 precision. Rendering checks the projection onto the measured fields.
    Source admission and numerical verification belong to reload.
    """
    rows = _rows(record)
    plan, measured = record.plan, record.measurement
    owner, source = measured.origin, measured.source
    values = [v for _, _, v in rows if v is not None]
    low, high = min(values, default=0.0), max(values, default=0.0)
    # Exact subtraction also covers a range wider than binary64's maximum.
    # Keep the endpoints as exact integer ratios. Cancelling denominators
    # before the single division avoids constructing three Fractions per row.
    lo, lo_den = low.as_integer_ratio()
    hi, hi_den = high.as_integer_ratio()
    span = hi * lo_den - lo * hi_den
    left = 90 + max(156, max(len(name) for name, _, _ in rows) * 9 + 24)
    start = left + max(240, max(len(args) for _, args, _ in rows) * 9 + 24)
    end = max(
        start + 440, len(plan.metric.metric_id) * 26 + 60, len(owner.stage) * 9 + 510
    )
    width, height = end + 272, 200 + 34 * len(rows)
    metric, execution = escape(plan.metric.metric_id), escape(measured.execution)
    origin = escape(f"{owner.run}  ·  {owner.stage}  ·  attempt {owner.attempt}")
    producer = escape(
        f"{source.run} / {source.attempt} / {source.stage} / {source.output}"
    )
    missing = len(rows) - len(values)
    count = len(rows)
    unit = "observation" if count == 1 else "observations"
    midpoint = (start + end) // 2
    history = (
        f'data-owner="{escape(record.citation.digest)}" ' if record.citation else ""
    )
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" data-execution="{execution}" '
        f'{history}width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="group" aria-labelledby="title desc">',
        f'<title id="title">{metric} · {count} {unit}</title>',
        f'<desc id="desc">Measured by {execution} for {origin}. '
        f"Input {producer}, SHA-256 {escape(source.identity.sha256)}. "
        "Each input shows its role, key and source row in parentheses.</desc>",
        """<style>
        text {font: 14px monospace; fill: #142e41; white-space: pre}
        .label {font: bold 12px sans-serif; letter-spacing: 1px; fill: #486376}
        .head {font: bold 26px sans-serif; fill: white}
        .meta {font: 13px monospace; fill: #d9eaf1}
        .score {font-weight: bold; fill: #006c61}
        .missing {fill: #974400}
        g:hover rect {fill: #e1f5f1}
        </style>""",
        '<rect width="100%" height="100%" fill="white"/>',
        f'<rect width="{width}" height="115" fill="#142e41"/>',
        f'<text x="24" y="36" class="head">{metric}</text>',
        f'<text x="24" y="68" class="meta">Run        {origin}</text>',
        f'<text x="24" y="91" class="meta">Execution  {execution}</text>',
        f'<text x="{width - 24}" y="36" text-anchor="end" class="meta">'
        f"VIPER  /  {escape(plan.policy)} policy</text>",
        f'<text x="{width - 24}" y="91" text-anchor="end" class="meta">'
        f"{len(values)} finite  ·  {missing} undefined</text>",
        '<text x="24" y="147" class="label">#</text>',
        '<text x="90" y="147" class="label">FIELD</text>',
        f'<text x="{left}" y="147" class="label">INPUT KEYS (ROW)</text>',
        f'<text x="{width - 24}" y="147" class="label" text-anchor="end">SCORE</text>',
    ]
    if span:
        svg.extend(
            [
                f'<text x="{start}" y="147">{low}</text>',
                f'<text x="{end}" y="147" text-anchor="end">{high}</text>',
            ]
        )
    elif values:
        svg.append(
            f'<text x="{midpoint}" y="147" text-anchor="middle" class="label">'
            "SINGLE VALUE</text>"
        )
    for i, (name, inputs, value) in enumerate(rows):
        y = 179 + i * 34
        score = repr(value) if value is not None else "undefined · zero norm"
        color = "score" if value is not None else "missing"
        stripe = "#f2f7fa" if i % 2 == 0 else "white"
        svg.extend(
            [
                f'<g role="img" data-ordinal="{i}" data-field="{escape(name)}" '
                f'aria-label="{escape(f"{i} {name} {inputs} {score}")}">',
                f'<rect y="{y - 17}" width="{width}" height="34" fill="{stripe}"/>',
                f'<text x="24" y="{y + 5}">{i}</text>',
                f'<text x="90" y="{y + 5}">{escape(name)}</text>',
                f'<text x="{left}" y="{y + 5}">{escape(inputs)}</text>',
                f'<text x="{width - 24}" y="{y + 5}" text-anchor="end" '
                f'class="{color}">{score}</text>',
            ]
        )
        if value is not None:
            n, den = value.as_integer_ratio()
            ratio = ((n * lo_den - lo * den) * hi_den) / (den * span) if span else 0.5
            x = start + ratio * (end - start)
            svg.append(
                f'<path d="M{start} {y}H{end}" stroke="#c2d4de" stroke-width="2"/>'
                f'<circle cx="{x:.2f}" cy="{y}" r="5" fill="#008574"/>'
            )
        svg.append("</g>")
    return "\n".join([*svg, "</svg>"])
