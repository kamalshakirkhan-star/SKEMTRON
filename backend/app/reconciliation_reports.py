from calendar import month_name
from datetime import datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def _amount(minor_units: int) -> Decimal:
    return Decimal(minor_units) / Decimal(100)


def _scope_label(
    from_day: int | None,
    to_day: int | None,
    summary_only: bool,
) -> str:
    if summary_only:
        return "Monthly summary only"
    if from_day is None and to_day is None:
        return "Entire month"
    selected_from = from_day or to_day
    selected_to = to_day or from_day
    if selected_from == selected_to:
        return f"Selected day: {selected_from}"
    return f"Selected days: {selected_from}-{selected_to}"


def _daily_rows(sheet: dict, from_day: int | None, to_day: int | None) -> list[dict]:
    saved = {entry["day"]: entry for entry in sheet["entries"]}
    selected_from = from_day or 1
    selected_to = to_day or sheet["month_days"]
    rows = []
    cumulative = 0
    for day in range(1, sheet["month_days"] + 1):
        entry = saved.get(day, {})
        total = entry.get("total_sale_minor", 0)
        atm = entry.get("atm_sale_minor", 0)
        expense = entry.get("expense_minor", 0)
        daily = total - atm - expense
        cumulative += daily
        if selected_from <= day <= selected_to:
            rows.append(
                {
                    "day": day,
                    "total": total,
                    "atm": atm,
                    "expense": expense,
                    "daily": daily,
                    "cumulative": cumulative,
                }
            )
    return rows


def build_excel_reconciliation_report(
    sheet: dict,
    generated_at: datetime,
    from_day: int | None = None,
    to_day: int | None = None,
    summary_only: bool = False,
) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Monthly Reconciliation"
    worksheet.sheet_view.showGridLines = False
    worksheet.merge_cells("A1:F1")
    worksheet["A1"] = "MONTHLY SALES RECONCILIATION"
    worksheet["A1"].font = Font(name="Times New Roman", size=16, bold=True)
    worksheet["A1"].alignment = Alignment(horizontal="center")
    worksheet.merge_cells("A2:F2")
    worksheet["A2"] = f"{month_name[sheet['month']]} {sheet['year']}"
    worksheet["A2"].font = Font(name="Times New Roman", size=12, bold=True)
    worksheet["A2"].alignment = Alignment(horizontal="center")
    worksheet.merge_cells("A3:F3")
    worksheet["A3"] = (
        f"Printed: {generated_at.strftime('%Y-%m-%d %H:%M %Z')} | "
        f"Scope: {_scope_label(from_day, to_day, summary_only)}"
    )
    worksheet["A3"].font = Font(name="Times New Roman", size=9)

    headings = [
        "Day",
        "Total Daily Sale",
        "ATM Daily Sale",
        "Daily Expenses",
        "Daily Balance",
        "Cumulative Balance",
    ]
    thin_gray = Side(style="thin", color="808080")
    border = Border(left=thin_gray, right=thin_gray, top=thin_gray, bottom=thin_gray)
    header_row = 5
    if not summary_only:
        for column, heading in enumerate(headings, start=1):
            cell = worksheet.cell(header_row, column, heading)
            cell.font = Font(name="Times New Roman", size=10, bold=True)
            cell.fill = PatternFill("solid", fgColor="E8EFEA")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border
        worksheet.row_dimensions[header_row].height = 30
        for row_number, entry in enumerate(
            _daily_rows(sheet, from_day, to_day), start=header_row + 1
        ):
            values = (
                entry["day"],
                _amount(entry["total"]),
                _amount(entry["atm"]),
                _amount(entry["expense"]),
                _amount(entry["daily"]),
                _amount(entry["cumulative"]),
            )
            for column, value in enumerate(values, start=1):
                cell = worksheet.cell(row_number, column, value)
                cell.font = Font(name="Times New Roman", size=10)
                cell.alignment = Alignment(horizontal="center" if column == 1 else "right")
                cell.border = border
                if column > 1:
                    cell.number_format = "#,##0.00"

    summary_start = max(header_row + 1, worksheet.max_row + 2)
    worksheet.merge_cells(start_row=summary_start, start_column=1, end_row=summary_start, end_column=6)
    summary_heading = worksheet.cell(summary_start, 1, "MONTHLY FINANCIAL SUMMARY")
    summary_heading.font = Font(name="Times New Roman", size=11, bold=True)
    summary_heading.fill = PatternFill("solid", fgColor="E8EFEA")
    summaries = (
        ("Total Monthly Sales", sheet["total_monthly_sales_minor"]),
        ("Total Monthly ATM Sales", sheet["total_monthly_atm_sales_minor"]),
        ("Total Monthly Expenses", sheet["total_monthly_expenses_minor"]),
        ("Total of Daily Balances", sheet["total_daily_balances_minor"]),
        ("Final Monthly Cumulative Balance", sheet["final_cumulative_balance_minor"]),
    )
    for offset, (label, amount) in enumerate(summaries, start=1):
        row_number = summary_start + offset
        worksheet.merge_cells(start_row=row_number, start_column=1, end_row=row_number, end_column=4)
        worksheet.cell(row_number, 1, label)
        worksheet.merge_cells(start_row=row_number, start_column=5, end_row=row_number, end_column=6)
        amount_cell = worksheet.cell(row_number, 5, _amount(amount))
        amount_cell.number_format = "#,##0.00"
        for cell in worksheet[row_number]:
            cell.font = Font(name="Times New Roman", size=10)
            cell.border = border
        amount_cell.alignment = Alignment(horizontal="right")

    signature_row = summary_start + len(summaries) + 2
    worksheet.merge_cells(start_row=signature_row, start_column=1, end_row=signature_row, end_column=3)
    worksheet.merge_cells(start_row=signature_row, start_column=4, end_row=signature_row, end_column=6)
    worksheet.cell(signature_row, 1, "Prepared by: ____________________")
    worksheet.cell(signature_row, 4, "Verified by: ____________________")
    for cell in worksheet[signature_row]:
        cell.font = Font(name="Times New Roman", size=10)

    for column, width in enumerate((10, 22, 22, 20, 20, 24), start=1):
        worksheet.column_dimensions[chr(64 + column)].width = width
    worksheet.freeze_panes = "A6"
    worksheet.sheet_properties.pageSetUpPr.fitToPage = True
    worksheet.page_setup.orientation = "landscape"
    worksheet.page_setup.fitToWidth = 1
    worksheet.page_setup.fitToHeight = 0
    worksheet.page_margins.left = 0.25
    worksheet.page_margins.right = 0.25
    worksheet.page_margins.top = 0.5
    worksheet.page_margins.bottom = 0.5

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_pdf_reconciliation_report(
    sheet: dict,
    generated_at: datetime,
    from_day: int | None = None,
    to_day: int | None = None,
    summary_only: bool = False,
) -> bytes:
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title="MONTHLY SALES RECONCILIATION",
    )
    title_style = ParagraphStyle(
        "ReconciliationTitle",
        fontName="Times-Bold",
        fontSize=15,
        leading=18,
        alignment=1,
        textColor=colors.black,
    )
    center_style = ParagraphStyle(
        "ReconciliationCenter",
        fontName="Times-Roman",
        fontSize=10,
        leading=13,
        alignment=1,
        textColor=colors.black,
    )
    small_style = ParagraphStyle(
        "ReconciliationMeta",
        fontName="Times-Roman",
        fontSize=8,
        leading=10,
        textColor=colors.black,
    )
    story = [
        Paragraph("MONTHLY SALES RECONCILIATION", title_style),
        Paragraph(f"{month_name[sheet['month']]} {sheet['year']}", center_style),
        Paragraph(
            f"Printed: {generated_at.strftime('%Y-%m-%d %H:%M %Z')} | "
            f"Scope: {_scope_label(from_day, to_day, summary_only)}",
            small_style,
        ),
        Spacer(1, 5 * mm),
    ]
    if not summary_only:
        data = [
            [
                "Day",
                "Total Daily Sale",
                "ATM Daily Sale",
                "Daily Expenses",
                "Daily Balance",
                "Cumulative Balance",
            ]
        ]
        for entry in _daily_rows(sheet, from_day, to_day):
            data.append(
                [
                    str(entry["day"]),
                    f"{_amount(entry['total']):,.2f}",
                    f"{_amount(entry['atm']):,.2f}",
                    f"{_amount(entry['expense']):,.2f}",
                    f"{_amount(entry['daily']):,.2f}",
                    f"{_amount(entry['cumulative']):,.2f}",
                ]
            )
        widths = [12 * mm] + [(document.width - 12 * mm) / 5] * 5
        table = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), "Times-Roman"),
                    ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EFEA")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                    ("ALIGN", (0, 0), (0, -1), "CENTER"),
                    ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.extend([table, Spacer(1, 5 * mm)])

    summary_data = [["MONTHLY FINANCIAL SUMMARY", ""]]
    summary_data.extend(
        [
            ["Total Monthly Sales", f"{_amount(sheet['total_monthly_sales_minor']):,.2f}"],
            ["Total Monthly ATM Sales", f"{_amount(sheet['total_monthly_atm_sales_minor']):,.2f}"],
            ["Total Monthly Expenses", f"{_amount(sheet['total_monthly_expenses_minor']):,.2f}"],
            ["Total of Daily Balances", f"{_amount(sheet['total_daily_balances_minor']):,.2f}"],
            [
                "Final Monthly Cumulative Balance",
                f"{_amount(sheet['final_cumulative_balance_minor']):,.2f}",
            ],
        ]
    )
    summary_table = Table(summary_data, colWidths=[95 * mm, 40 * mm], hAlign="LEFT")
    summary_table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (1, 0)),
                ("FONTNAME", (0, 0), (-1, -1), "Times-Roman"),
                ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EFEA")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (1, 1), (1, -1), "RIGHT"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.extend(
        [
            summary_table,
            Spacer(1, 9 * mm),
            Table(
                [["Prepared by: ______________________________", "Verified by: ______________________________"]],
                colWidths=[document.width / 2, document.width / 2],
                style=TableStyle(
                    [
                        ("FONTNAME", (0, 0), (-1, -1), "Times-Roman"),
                        ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ]
                ),
            ),
        ]
    )
    document.build(story)
    return output.getvalue()
