"""Render the maintained progress summary as a PDF with interactive checkboxes.

Document generation requires ReportLab; emulator and RTL tests do not.
"""
import argparse
from html import escape, unescape
from pathlib import Path
import re
from urllib.parse import urljoin

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
LINK_BASE = 'https://github.com/Saiikishen/MultiProtocol_Emulator/blob/main/docs/'


def plain(text):
    return text.translate(str.maketrans({'\u2013': '-', '\u2014': '-', '\u2212': '-',
                                       '\u2011': '-', '\u2019': "'", '\u2018': "'",
                                       '\u201c': '"', '\u201d': '"', '\u00a0': ' '}))


def markup(text):
    value = escape(plain(text))
    value = re.sub(r'`([^`]+)`', r'<font name="Courier" size="9">\1</font>', value)
    value = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', value)

    def link(match):
        target = urljoin(LINK_BASE, unescape(match.group(2)))
        return f'<link href="{escape(target, quote=True)}" color="#24577A">{match.group(1)}</link>'

    return re.sub(r'\[([^\]]+)\]\(([^)]+)\)', link, value)


BODY = ParagraphStyle('Body', fontName='Helvetica', fontSize=10.5, leading=14.5,
                      textColor=colors.black, spaceAfter=8, allowWidows=0, allowOrphans=0)
TITLE = ParagraphStyle('Title', parent=BODY, fontName='Helvetica-Bold', fontSize=23,
                       leading=28, spaceAfter=12, keepWithNext=True)
H1 = ParagraphStyle('Heading1', parent=BODY, fontName='Helvetica-Bold', fontSize=15,
                    leading=19, spaceBefore=14, spaceAfter=8, keepWithNext=True)
H2 = ParagraphStyle('Heading2', parent=BODY, fontName='Helvetica-Bold', fontSize=12,
                    leading=16, spaceBefore=10, spaceAfter=6, keepWithNext=True)
CELL = ParagraphStyle('Cell', parent=BODY, fontSize=9.5, leading=12.5, spaceAfter=0)
CELL_HEAD = ParagraphStyle('CellHead', parent=CELL, fontName='Helvetica-Bold')
META = ParagraphStyle('Meta', parent=BODY, fontSize=9.5, textColor=colors.HexColor('#555555'))


class ChecklistItem(Flowable):
    def __init__(self, text, checked, index):
        super().__init__()
        self.paragraph = Paragraph(markup(text), BODY)
        self.checked = checked
        self.index = index
        self.label = plain(re.sub(r'[*`]', '', text))

    def wrap(self, available_width, available_height):
        self.width = available_width
        _, self.text_height = self.paragraph.wrap(available_width - 20, available_height)
        self.height = self.text_height + 8
        return self.width, self.height

    def draw(self):
        self.paragraph.drawOn(self.canv, 20, 8)
        self.canv.acroForm.checkbox(
            name=f'work_{self.index:02d}', tooltip=self.label[:240], checked=self.checked,
            x=0, y=self.height - 12, size=10, relative=True, buttonStyle='check',
            borderWidth=0.7, borderColor=colors.HexColor('#666666'),
            fillColor=colors.white, textColor=colors.black, forceBorder=True,
        )


class ProgressDocument(SimpleDocTemplate):
    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name in ('Heading1', 'Heading2'):
            title = flowable.getPlainText()
            bookmark = 'heading_' + str(self.seq.nextf('heading'))
            self.canv.bookmarkPage(bookmark)
            self.canv.addOutlineEntry(title, bookmark, level=int(flowable.style.name[-1]) - 1)


def footer(canvas, document):
    canvas.saveState()
    canvas.setFont('Helvetica', 8)
    canvas.setFillColor(colors.HexColor('#666666'))
    canvas.drawString(54, 30, 'MultiProtocol Emulator | Progress and remaining work | 30 November 2026')
    canvas.drawRightString(letter[0] - 54, 30, str(document.page))
    canvas.restoreState()


def build(source, output):
    lines = Path(source).read_text(encoding='utf-8').splitlines()
    story, checklist_count = [], 0
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line:
            continue
        if line.startswith('|'):
            rows = [line]
            while index < len(lines) and lines[index].strip().startswith('|'):
                rows.append(lines[index].strip())
                index += 1
            records = []
            for row in rows:
                values = [cell.strip() for cell in row.strip('|').split('|')]
                if all(re.fullmatch(r'[-: ]+', cell) for cell in values):
                    continue
                style = CELL_HEAD if not records else CELL
                records.append([Paragraph(markup(cell), style) for cell in values])
            widths = [96, 198, 210] if len(records[0]) == 3 else [504 / len(records[0])] * len(records[0])
            table = Table(records, colWidths=widths, repeatRows=1, hAlign='LEFT')
            table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#F2F2F2')),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#D9D9D9')),
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (0, 0), (-1, -1), 8),
                ('RIGHTPADDING', (0, 0), (-1, -1), 8),
                ('TOPPADDING', (0, 0), (-1, -1), 8),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ]))
            story.extend([Spacer(1, 3), table, Spacer(1, 10)])
        elif line.startswith('# '):
            story.append(Paragraph(markup(line[2:]), TITLE))
        elif line.startswith('## '):
            story.append(Paragraph(markup(line[3:]), H1))
        elif line.startswith('### '):
            story.append(Paragraph(markup(line[4:]), H2))
        elif re.match(r'- \[[ xX]\] ', line):
            checklist_count += 1
            story.append(ChecklistItem(line[6:], line[3].lower() == 'x', checklist_count))
        else:
            paragraph = [line]
            while index < len(lines) and lines[index].strip() and not re.match(r'[#|]|- \[', lines[index]):
                paragraph.append(lines[index].strip())
                index += 1
            style = META if line.startswith('Status date:') else BODY
            story.append(Paragraph(markup(' '.join(paragraph)), style))
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    document = ProgressDocument(str(output), pagesize=letter,
                                leftMargin=54, rightMargin=54, topMargin=48, bottomMargin=48,
                                title='MultiProtocol Emulator progress and remaining work',
                                author='Saikishen', subject='Work completed through Day 4 and remaining acceptance checklist')
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f'Created {output} with {checklist_count} interactive checklist items')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'docs/project-status.md')
    parser.add_argument('--output', type=Path, default=ROOT / 'output/pdf/MultiProtocol_Emulator_Progress_and_Checklist.pdf')
    arguments = parser.parse_args()
    build(arguments.source, arguments.output)
