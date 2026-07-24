# -*- coding: utf-8 -*-
"""极简 XLSX 写入器。

为了发布包体积和依赖稳定性，这里没有引入 openpyxl，而是直接生成 Office Open
XML 需要的 zip 包结构。上层只需要传入 sheets/header/rows/widths，本模块负责
生成 workbook、worksheet、styles、sharedStrings 等 XML。
"""
import datetime
import zipfile


def xml_escape(value):
    """转义 XML 文本中的特殊字符。"""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def column_name(column_index):
    """把 1-based 列号转成 Excel 列名，例如 1 -> A，27 -> AA。"""
    name = ""
    while column_index:
        column_index, remainder = divmod(column_index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def cell_ref(row_index, column_index):
    return f"{column_name(column_index)}{row_index}"


def cell_xml(row_index, column_index, value, style_id=None, shared_strings=None):
    """生成单个单元格 XML。"""
    if value is None:
        return ""

    ref = cell_ref(row_index, column_index)
    style_attr = f' s="{style_id}"' if style_id is not None else ""

    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"{style_attr}><v>{1 if value else 0}</v></c>'

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}"{style_attr}><v>{value:.10g}</v></c>'

    text = str(value)
    if shared_strings is not None:
        return f'<c r="{ref}" t="s"{style_attr}><v>{shared_strings[text]}</v></c>'

    escaped_text = xml_escape(text)
    space_attr = ' xml:space="preserve"' if text != text.strip() else ""
    return (
        f'<c r="{ref}" t="inlineStr"{style_attr}>'
        f"<is><t{space_attr}>{escaped_text}</t></is></c>"
    )


def shared_strings(sheets):
    """收集所有字符串，生成共享字符串表索引。"""
    values = []
    index_by_value = {}
    total_count = 0
    for sheet in sheets:
        for row_values in [sheet["headers"]] + sheet["rows"]:
            for value in row_values:
                if value is None or isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)):
                    continue

                total_count += 1
                text = str(value)
                if text not in index_by_value:
                    index_by_value[text] = len(values)
                    values.append(text)
    return index_by_value, values, total_count


def shared_strings_xml(values, total_count):
    """生成 xl/sharedStrings.xml。"""
    strings_xml = []
    for text in values:
        escaped_text = xml_escape(text)
        space_attr = ' xml:space="preserve"' if text != text.strip() else ""
        strings_xml.append(f"<si><t{space_attr}>{escaped_text}</t></si>")
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'count="{total_count}" uniqueCount="{len(values)}">'
        f'{"".join(strings_xml)}</sst>'
    )


def sheet_xml(headers, rows, widths, shared_string_map=None):
    """生成单个 worksheet XML。"""
    row_xml = []
    all_rows = [headers] + rows
    for row_index, row_values in enumerate(all_rows, start=1):
        cells = []
        for column_index, value in enumerate(row_values, start=1):
            style_id = 1 if row_index == 1 else (
                2 if isinstance(value, (int, float)) and not isinstance(value, bool)
                else None
            )
            item = cell_xml(
                row_index,
                column_index,
                value,
                style_id=style_id,
                shared_strings=shared_string_map,
            )
            if item:
                cells.append(item)
        row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    last_row = max(1, len(all_rows))
    last_column = max(1, len(headers))
    dimension = f"A1:{cell_ref(last_row, last_column)}"
    cols = "".join(
        (
            f'<col min="{index}" max="{index}" width="{width}" '
            f'customWidth="1"/>'
        )
        for index, width in enumerate(widths, start=1)
    )
    auto_filter = f'<autoFilter ref="{dimension}"/>' if rows and headers else ""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheetViews><sheetView showGridLines="0" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '<selection pane="bottomLeft"/></sheetView></sheetViews>'
        '<sheetFormatPr defaultRowHeight="18"/>'
        f"<cols>{cols}</cols>"
        f'<sheetData>{"".join(row_xml)}</sheetData>'
        f"{auto_filter}"
        "</worksheet>"
    )


def styles_xml():
    """生成基础样式：表头、数字单元格和默认样式。"""
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><color theme="1"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
        '</fonts>'
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/>'
        '<bgColor indexed="64"/></patternFill></fill>'
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border><left style="thin"><color rgb="FFD9E2F3"/></left>'
        '<right style="thin"><color rgb="FFD9E2F3"/></right>'
        '<top style="thin"><color rgb="FFD9E2F3"/></top>'
        '<bottom style="thin"><color rgb="FFD9E2F3"/></bottom>'
        '<diagonal/></border>'
        '</borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" '
        'borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" '
        'applyFont="1" applyFill="1" applyBorder="1">'
        '<alignment horizontal="center"/></xf>'
        '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" '
        'applyNumberFormat="1"><alignment horizontal="right"/></xf>'
        '</cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
        '</cellStyles>'
        '</styleSheet>'
    )


def write_xlsx_workbook(filepath, sheets):
    """写出完整 XLSX 文件。"""
    now = datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    sheet_overrides = []
    workbook_sheets = []
    workbook_rels = []
    shared_string_map, shared_string_values, shared_string_count = shared_strings(sheets)

    for index, sheet in enumerate(sheets, start=1):
        sheet_overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{index}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/>'
        )
        workbook_sheets.append(
            f'<sheet name="{xml_escape(sheet["name"])}" sheetId="{index}" '
            f'r:id="rId{index}"/>'
        )
        workbook_rels.append(
            f'<Relationship Id="rId{index}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
            f'relationships/worksheet" Target="worksheets/sheet{index}.xml"/>'
        )

    styles_rid = len(sheets) + 1
    workbook_rels.append(
        f'<Relationship Id="rId{styles_rid}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/styles" Target="styles.xml"/>'
    )
    shared_strings_rid = len(sheets) + 2
    workbook_rels.append(
        f'<Relationship Id="rId{shared_strings_rid}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/sharedStrings" Target="sharedStrings.xml"/>'
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        '<Override PartName="/docProps/app.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
        f'{"".join(sheet_overrides)}</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        '<Relationship Id="rId3" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" '
        'Target="docProps/app.xml"/>'
        '</Relationships>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(workbook_sheets)}</sheets></workbook>'
    )
    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{"".join(workbook_rels)}</Relationships>'
    )
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        '<dc:creator>MT5 Monitor</dc:creator>'
        '<cp:lastModifiedBy>MT5 Monitor</cp:lastModifiedBy>'
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
        '</cp:coreProperties>'
    )
    app_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
        '<Application>MT5 Monitor</Application></Properties>'
    )

    with zipfile.ZipFile(filepath, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("docProps/core.xml", core_xml)
        archive.writestr("docProps/app.xml", app_xml)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        archive.writestr("xl/styles.xml", styles_xml())
        archive.writestr(
            "xl/sharedStrings.xml",
            shared_strings_xml(shared_string_values, shared_string_count)
        )
        for index, sheet in enumerate(sheets, start=1):
            archive.writestr(
                f"xl/worksheets/sheet{index}.xml",
                sheet_xml(
                    sheet["headers"],
                    sheet["rows"],
                    sheet["widths"],
                    shared_string_map=shared_string_map,
                )
            )
