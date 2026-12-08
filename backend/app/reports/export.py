"""Measured snapshot exports for the PDF and Excel review."""

from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

PURPLE = colors.HexColor("#8140b6")
INK = colors.HexColor("#241535")
PALE = colors.HexColor("#f4edf9")

STEP_NAMES = {"generate": "Answer", "retrieve": "Knowledge search", "stt": "Speech to text", "vision_describe": "Image understanding", "tool_calc": "Calculation", "tool_sympy": "Symbolic math", "verify_llm": "Verification", "cache_lookup": "Cache lookup", "fuse": "Combine answers"}
METRIC_NAMES = {"quality_delta": "Quality difference", "cost_saved_usd_eq": "Reference cost saved (USD)", "cost_saved_pct": "Reference cost saved (%)", "latency_saved_ms": "Latency saved (ms)", "tokens_saved": "Tokens saved"}


def readable_pathway(shape: str) -> str:
    dependencies = {}
    for part in shape.split(" | "):
        name, _, prior = part.partition("<-")
        dependencies[name] = [value for value in prior.split(",") if value]
    ordered: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for prior in dependencies.get(name, []):
            if prior in dependencies:
                visit(prior)
        ordered.append(STEP_NAMES.get(name, name.replace("_", " ").title()))

    for name in dependencies:
        visit(name)
    return "Request → " + " → ".join(ordered) + " → Result"


def label(value: Any) -> str:
    if value is None:
        return "Not measured"
    if isinstance(value, float):
        return f"{value:,.3f}"
    return str(value)


def paragraph(value: Any) -> Paragraph:
    return Paragraph(escape(label(value)), getSampleStyleSheet()["BodyText"])


def table(headers: list[str], rows: list[list[Any]], widths: list[float]) -> Table:
    data = [[paragraph(item) for item in headers]]
    data += [[paragraph(item) for item in row] for row in rows]
    if not rows:
        data.append([paragraph("No recorded results")] + [paragraph("") for _ in headers[1:]])
    result = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    result.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eee3f7")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
                ("LINEBELOW", (0, 0), (-1, 0), 1.2, PURPLE),
                ("LINEBELOW", (0, 1), (-1, -1), 0.25, colors.HexColor("#ded2e8")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return result


def chart(values: list[float], kind: str) -> Drawing | None:
    if not values:
        return None
    drawing = Drawing(450, 170)
    plot: Any = HorizontalLineChart() if kind == "line" else VerticalBarChart()
    plot.x, plot.y, plot.width, plot.height = 42, 25, 380, 125
    plot.data = [values]
    plot.valueAxis.valueMin = 0
    plot.valueAxis.valueMax = max(values) * 1.15 or 1
    plot.valueAxis.valueStep = max(plot.valueAxis.valueMax / 4, 0.25)
    plot.categoryAxis.labels.fontSize = 7
    if kind == "line":
        plot.lines[0].strokeColor = PURPLE
        plot.lines[0].strokeWidth = 2
    else:
        plot.bars[0].fillColor = PURPLE
    drawing.add(plot)
    return drawing


def pdf_report(snapshot: dict[str, Any]) -> bytes:
    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
    )
    styles = getSampleStyleSheet()
    styles["Title"].textColor = PURPLE
    styles["Heading2"].textColor = PURPLE
    styles["Title"].fontSize = 24
    styles["Title"].leading = 29
    styles["Heading2"].spaceBefore = 14
    styles["Heading2"].spaceAfter = 6
    styles["Heading2"].keepWithNext = True
    styles["BodyText"].textColor = INK
    story: list[Any] = []

    def heading(title: str) -> None:
        story.extend([Spacer(1, 12), Paragraph(escape(title), styles["Heading2"])])

    hero = Table([
        [Paragraph("NeuroRoute | Inference review", ParagraphStyle("HeroTitle", parent=styles["Title"], textColor=colors.white))],
        [Paragraph("Inference and routing review", ParagraphStyle("HeroSubtitle", parent=styles["BodyText"], fontSize=11, textColor=colors.HexColor("#e6d4f2")))],
    ], colWidths=[475])
    hero.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#241535")),
        ("LEFTPADDING", (0, 0), (-1, -1), 18),
        ("RIGHTPADDING", (0, 0), (-1, -1), 18),
        ("TOPPADDING", (0, 0), (-1, 0), 17),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 17),
        ("LINEBELOW", (0, -1), (-1, -1), 3, PURPLE),
    ]))
    story.append(hero)
    story.append(
        paragraph(
            f"Generated {snapshot['generated_at']:%Y-%m-%d %H:%M UTC} | "
            f"Last {snapshot['period_days']} days"
        )
    )
    story.append(Spacer(1, 12))
    story.append(paragraph(snapshot["methodology"]))
    if snapshot["sample_truncated"]:
        story.append(
            paragraph("Sample cap reached: reported values describe a subset of this period.")
        )
    overview = snapshot["overview"]
    heading("Executive summary")
    story.append(Paragraph(f"{overview['requests']} requests &nbsp;&nbsp;|&nbsp;&nbsp; {overview['completed']} completed &nbsp;&nbsp;|&nbsp;&nbsp; {snapshot['savings']['paired_samples']} quality-scored comparisons", styles["Heading2"]))
    story.append(
        table(
            ["Measure", "Observed value"],
            [
                ["Requests", overview["requests"]],
                ["Completed", overview["completed"]],
                ["Mean latency (ms)", overview["latency_ms"]["mean"]],
                ["p95 latency (ms)", overview["latency_ms"]["p95"]],
                ["Cache hit rate", overview["cache_hit_rate"]],
                [
                    "Equivalent reference cost (USD)",
                    overview["equivalent_cost_usd"] if overview["cost_sample_count"] else None,
                ],
            ],
            [255, 220],
        )
    )
    heading("Review coverage")
    story.append(
        table(
            ["Feature", "Recorded evidence"],
            [
                [key.replace("_", " ").title(), "Yes" if value else "No recorded result"]
                for key, value in snapshot["coverage"].items()
            ],
            [255, 220],
        )
    )
    heading("Completed feature paths")
    story.append(
        table(
            ["Feature node", "Completed requests"],
            [
                [name.replace("_", " ").title(), count]
                for name, count in snapshot.get("feature_results", {}).items()
            ],
            [255, 220],
        )
    )
    heading("Request activity")
    series = snapshot["requests_series"]["items"]
    request_chart = chart([float(item["value"]) for item in series], "line" if len(series) > 1 else "bar")
    if request_chart:
        story.append(request_chart)
    story.append(
        table(
            ["Date", "Requests"], [[item["bucket"], item["value"]] for item in series], [255, 220]
        )
    )
    heading("Routing and model performance")
    models = snapshot["models"]["items"]
    model_chart = chart([float(item["calls"]) for item in models[:12]], "bar")
    if model_chart:
        story.append(model_chart)
    story.append(
        table(
            ["Provider / model", "Calls", "Errors", "p95 ms"],
            [
                [
                    f"{item['provider']} / {item['model_id']}",
                    item["calls"],
                    f"{item['error_rate']:.1%}",
                    item["latency_ms"]["p95"],
                ]
                for item in models
            ],
            [210, 70, 80, 115],
        )
    )
    heading("Execution pathways")
    story.append(
        table(
            ["Pathway", "Count"],
            [[readable_pathway(item["shape"]), item["count"]] for item in snapshot["pathways"]["items"]],
            [380, 95],
        )
    )
    heading("Confidence and feedback")
    calibration = snapshot["calibration"]
    story.append(
        paragraph(
            f"Rated samples: {calibration['sample_size']}; "
            f"expected calibration error: {label(calibration['ece'])}"
        )
    )
    story.append(
        table(
            ["Confidence range", "Samples", "Mean confidence", "Positive feedback"],
            [
                [
                    f"{item['lower']:.0%}–{item['upper']:.0%}",
                    item["samples"],
                    item["mean_confidence"],
                    item["observed_positive_rate"],
                ]
                for item in calibration["bins"] if item["samples"] > 0
            ],
            [130, 85, 130, 130],
        )
    )
    heading("Paired evaluation")
    savings = snapshot["savings"]
    story.append(
        paragraph(
            f"Quality-scored comparisons: {savings['paired_samples']}."
        )
    )
    story.append(
        table(
            ["Metric", "Mean", "Samples", "95% interval"],
            [
                [
                    METRIC_NAMES.get(name, name.replace("_", " ").title()),
                    item["mean"],
                    item["samples"],
                    ", ".join(map(label, item["ci95"])) if item["ci95"] else "Not available",
                ]
                for name, item in savings["metrics"].items()
            ],
            [210, 85, 75, 105],
        )
    )
    heading("Learning decisions")
    story.append(paragraph(f"Bandit pulls: {snapshot['bandit']['pulls']}"))
    story.append(
        table(
            ["Provider / model", "Pulls", "Labeled", "Observed quality"],
            [
                [
                    f"{item['provider']} / {item['model_id']}",
                    item["pulls"],
                    item["labeled"],
                    item["mean_observed_quality"],
                ]
                for item in snapshot["bandit"]["items"]
            ],
            [210, 80, 80, 105],
        )
    )
    heading("Benchmark evaluations")
    story.append(
        table(
            ["Run", "Status", "Judged", "Adaptive quality", "Baseline quality"],
            [
                [
                    f"Evaluation {index + 1}",
                    item["status"],
                    item["summary"]["judged"],
                    item["summary"]["adaptive_mean_quality"],
                    item["summary"]["baseline_mean_quality"],
                ]
                for index, item in enumerate(snapshot["benchmarks"])
            ],
            [155, 75, 65, 90, 90],
        )
    )
    heading("Benchmark categories")
    story.append(
        table(
            ["Run", "Category", "Judged", "Adaptive quality", "Baseline quality"],
            [
                [
                    f"Evaluation {index + 1}",
                    category,
                    summary["judged"],
                    summary["adaptive_mean_quality"],
                    summary["baseline_mean_quality"],
                ]
                for index, item in enumerate(snapshot["benchmarks"])
                for category, summary in item["summary"]["categories"].items()
            ],
            [130, 110, 65, 85, 85],
        )
    )
    heading("Recent requests")
    story.append(
        table(
            ["Request", "Status", "Latency ms", "Tokens in / out", "Confidence"],
            [
                [
                    item["request_label"],
                    item["status"],
                    item["latency_ms"],
                    f"{label(item['tokens_in'])} / {label(item['tokens_out'])}",
                    item["confidence"],
                ]
                for item in snapshot.get("recent_traces", [])
            ],
            [175, 70, 85, 85, 60],
        )
    )
    heading("Knowledge base")
    story.append(
        table(
            ["Document", "Status"],
            [
                [item["filename"] or "Untitled document", item["status"]]
                for item in snapshot["knowledge"]["items"]
            ],
            [355, 120],
        )
    )
    heading("Provider health")
    story.append(
        table(
            ["Provider", "State"],
            [
                [item.get("provider") or item.get("name"), item.get("state") or item.get("status")]
                for item in snapshot["providers"]
            ],
            [255, 220],
        )
    )

    def page_footer(canvas: Any, document: Any) -> None:
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#ded2e8"))
        canvas.line(20 * mm, 16 * mm, A4[0] - 20 * mm, 16 * mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#675873"))
        canvas.drawString(20 * mm, 11 * mm, "NeuroRoute measured review")
        canvas.drawRightString(A4[0] - 20 * mm, 11 * mm, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
    return output.getvalue()


def excel_report(snapshot: dict[str, Any]) -> bytes:
    workbook = Workbook()
    intro = workbook.worksheets[0]
    intro.title = "Review"

    def sheet(name: str, headers: list[str], rows: list[list[Any]]) -> Any:
        ws = workbook.create_sheet(name)
        ws.append(headers)
        for row in rows:
            ws.append([excel_cell(value) for value in row])
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.tabColor = "8140B6"
        ws.row_dimensions[1].height = 28
        for cell in ws[1]:
            cell.fill = PatternFill("solid", fgColor="341746")
            cell.font = Font(name="Aptos", size=11, color="FFFFFF", bold=True)
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for row in ws.iter_rows(min_row=2):
            ws.row_dimensions[row[0].row].height = 23
            for cell in row:
                cell.fill = PatternFill("solid", fgColor="F4EDF9" if cell.row % 2 == 0 else "FFFFFF")
                cell.font = Font(name="Aptos", size=10, color="241535")
                cell.alignment = Alignment(vertical="center", wrap_text=True)
                if isinstance(cell.value, float):
                    header = str(ws.cell(1, cell.column).value or "").lower()
                    cell.number_format = "0.0%" if any(term in header for term in ("quality", "error rate", "confidence", "positive rate")) else "#,##0.000000" if "cost" in header else "#,##0.0"
        for column in ws.columns:
            letter = column[0].column_letter
            ws.column_dimensions[letter].width = min(
                55, max(14, max(len(str(cell.value or "")) for cell in column) + 3)
            )
        return ws

    intro.sheet_view.showGridLines = False
    intro.sheet_properties.tabColor = "8140B6"
    intro.merge_cells("A1:F2")
    intro["A1"] = "NeuroRoute | Review report"
    intro["A1"].fill = PatternFill("solid", fgColor="341746")
    intro["A1"].font = Font(name="Aptos Display", size=23, bold=True, color="FFFFFF")
    intro["A1"].alignment = Alignment(vertical="center", indent=1)
    intro.row_dimensions[1].height = 28
    intro.row_dimensions[2].height = 22
    intro.merge_cells("A3:F3")
    intro["A3"] = f"Last {snapshot['period_days']} days  |  Generated {snapshot['generated_at']:%Y-%m-%d %H:%M UTC}"
    intro["A3"].font = Font(name="Aptos", size=11, color="63308A")
    for column in "ABCDEF":
        intro.column_dimensions[column].width = 22
    summary_cells = [
        ("A5", "Requests", "B5", snapshot["overview"]["requests"]),
        ("C5", "Completed", "D5", snapshot["overview"]["completed"]),
        ("E5", "Judged pairs", "F5", snapshot["savings"]["paired_samples"]),
        ("A7", "Mean latency (ms)", "B7", snapshot["overview"]["latency_ms"]["mean"]),
        ("C7", "Cache hit rate", "D7", snapshot["overview"]["cache_hit_rate"]),
        ("E7", "Model calls", "F7", snapshot["models"]["model_calls"]),
    ]
    for label_cell, title, value_cell, value in summary_cells:
        intro[label_cell] = title
        intro[label_cell].font = Font(name="Aptos", size=10, color="63308A", bold=True)
        intro[value_cell] = value
        intro[value_cell].font = Font(name="Aptos Display", size=16, color="241535", bold=True)
        intro[value_cell].fill = PatternFill("solid", fgColor="F4EDF9")
    intro["D7"].number_format = "0.0%"
    intro.merge_cells("A10:F10")
    intro["A10"] = "Detailed activity, models, routing, and evaluations are organized in the tabs below."
    intro["A10"].font = Font(name="Aptos", size=10, color="5A526D")
    sheet(
        "Coverage",
        ["Feature", "Recorded evidence"],
        [[key.replace("_", " ").title(), value] for key, value in snapshot["coverage"].items()],
    )
    sheet(
        "Feature paths",
        ["Feature node", "Completed requests"],
        [
            [name.replace("_", " ").title(), count]
            for name, count in snapshot.get("feature_results", {}).items()
        ],
    )
    activity = sheet(
        "Daily activity",
        ["Date", "Requests", "Mean latency ms"],
        [
            [
                item["bucket"],
                item["value"],
                next(
                    (
                        lat["value"]
                        for lat in snapshot["latency_series"]["items"]
                        if lat["bucket"] == item["bucket"]
                    ),
                    None,
                ),
            ]
            for item in snapshot["requests_series"]["items"]
        ],
    )
    if activity.max_row > 1:
        line = LineChart()
        line.title = "Requests by day"
        line.y_axis.title = "Requests"
        line.x_axis.title = "Date"
        line.add_data(
            Reference(activity, min_col=2, min_row=1, max_row=activity.max_row),
            titles_from_data=True,
        )
        line.set_categories(Reference(activity, min_col=1, min_row=2, max_row=activity.max_row))
        activity.add_chart(line, "E2")
        summary_chart = BarChart()
        summary_chart.title = "Request activity"
        summary_chart.y_axis.title = "Requests"
        summary_chart.add_data(Reference(activity, min_col=2, min_row=1, max_row=activity.max_row), titles_from_data=True)
        summary_chart.set_categories(Reference(activity, min_col=1, min_row=2, max_row=activity.max_row))
        summary_chart.width = 18
        summary_chart.height = 8
        intro.add_chart(summary_chart, "A13")
    models = sheet(
        "Models",
        ["Provider", "Model", "Calls", "Error rate", "p95 latency ms", "Unknown usage calls"],
        [
            [
                item["provider"],
                item["model_id"],
                item["calls"],
                item["error_rate"],
                item["latency_ms"]["p95"],
                item["unknown_usage_calls"],
            ]
            for item in snapshot["models"]["items"]
        ],
    )
    if models.max_row > 1:
        bar = BarChart()
        bar.title = "Model calls"
        bar.y_axis.title = "Calls"
        bar.add_data(
            Reference(models, min_col=3, min_row=1, max_row=models.max_row), titles_from_data=True
        )
        bar.set_categories(Reference(models, min_col=2, min_row=2, max_row=models.max_row))
        models.add_chart(bar, "H2")
    sheet(
        "Pathways",
        ["Execution shape", "Count"],
        [[readable_pathway(item["shape"]), item["count"]] for item in snapshot["pathways"]["items"]],
    )
    calibration_sheet = sheet(
        "Calibration",
        ["Lower", "Upper", "Samples", "Mean confidence", "Observed positive rate"],
        [
            [
                item["lower"],
                item["upper"],
                item["samples"],
                item["mean_confidence"],
                item["observed_positive_rate"],
            ]
            for item in snapshot["calibration"]["bins"] if item["samples"] > 0
        ],
    )
    if snapshot["calibration"]["sample_size"]:
        calibration_chart = LineChart()
        calibration_chart.title = "Confidence and observed feedback"
        calibration_chart.y_axis.title = "Rate"
        calibration_chart.add_data(
            Reference(
                calibration_sheet,
                min_col=4,
                max_col=5,
                min_row=1,
                max_row=calibration_sheet.max_row,
            ),
            titles_from_data=True,
        )
        calibration_chart.set_categories(
            Reference(calibration_sheet, min_col=1, min_row=2, max_row=calibration_sheet.max_row)
        )
        calibration_sheet.add_chart(calibration_chart, "G2")
    sheet(
        "Savings",
        ["Metric", "Mean", "Samples", "95% lower", "95% upper", "Reason"],
        [
            [
                METRIC_NAMES.get(name, name.replace("_", " ").title()),
                item["mean"],
                item["samples"],
                *(item["ci95"] or [None, None]),
                item.get("reason"),
            ]
            for name, item in snapshot["savings"]["metrics"].items()
        ],
    )
    sheet(
        "Learning",
        ["Provider", "Model", "Pulls", "Labeled", "Observed quality", "Estimated reward"],
        [
            [
                item["provider"],
                item["model_id"],
                item["pulls"],
                item["labeled"],
                item["mean_observed_quality"],
                item["estimated_reward"],
            ]
            for item in snapshot["bandit"]["items"]
        ],
    )
    benchmark_sheet = sheet(
        "Benchmarks",
        [
            "Evaluation",
            "Status",
            "Total",
            "Judged",
            "Adaptive quality",
            "Baseline quality",
            "Quality retained %",
        ],
        [
            [
                f"Evaluation {index + 1}",
                item["status"],
                item["summary"]["total"],
                item["summary"]["judged"],
                item["summary"]["adaptive_mean_quality"],
                item["summary"]["baseline_mean_quality"],
                item["summary"]["quality_retained_pct"],
            ]
            for index, item in enumerate(snapshot["benchmarks"])
        ],
    )
    if benchmark_sheet.max_row > 1:
        quality_chart = BarChart()
        quality_chart.title = "Benchmark mean quality"
        quality_chart.add_data(
            Reference(
                benchmark_sheet, min_col=5, max_col=6, min_row=1, max_row=benchmark_sheet.max_row
            ),
            titles_from_data=True,
        )
        quality_chart.set_categories(
            Reference(benchmark_sheet, min_col=1, min_row=2, max_row=benchmark_sheet.max_row)
        )
        benchmark_sheet.add_chart(quality_chart, "I2")
    sheet(
        "Knowledge",
        ["Name", "Status"],
        [
            [item["filename"] or "Untitled document", item["status"]]
            for item in snapshot["knowledge"]["items"]
        ],
    )
    sheet(
        "Benchmark categories",
        [
            "Evaluation",
            "Category",
            "Total",
            "Judged",
            "Adaptive quality",
            "Baseline quality",
            "Quality retained %",
        ],
        [
            [
                f"Evaluation {index + 1}",
                category,
                summary["total"],
                summary["judged"],
                summary["adaptive_mean_quality"],
                summary["baseline_mean_quality"],
                summary["quality_retained_pct"],
            ]
            for index, item in enumerate(snapshot["benchmarks"])
            for category, summary in item["summary"]["categories"].items()
        ],
    )
    sheet(
        "Recent requests",
        [
            "Request",
            "Created (UTC)",
            "Status",
            "Latency ms",
            "Tokens in",
            "Tokens out",
            "Reference cost USD",
            "Confidence",
        ],
        [
            [
                item["request_label"],
                item["created_at"],
                item["status"],
                item["latency_ms"],
                item["tokens_in"],
                item["tokens_out"],
                item["reference_cost_usd"],
                item["confidence"],
            ]
            for item in snapshot.get("recent_traces", [])
        ],
    )
    sheet(
        "Providers",
        ["Provider", "State"],
        [
            [item.get("provider") or item.get("name"), item.get("state") or item.get("status")]
            for item in snapshot["providers"]
        ],
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def excel_cell(value: Any) -> Any:
    if value is None or isinstance(value, (int, float, bool)):
        return value
    content = value if isinstance(value, str) else str(value)
    return "'" + content if content.startswith(("=", "+", "-", "@", "\t", "\r")) else content
