"""Bench recordings as Excel saves them, for the trade-study traces and the Measured Battery Lab.

Both importers read UTF-8, with or without a byte-order mark, and UTF-16 with one, such as Excel's
Unicode Text, with columns separated by commas, semicolons or tabs (review findings SC-03 and SC-16).
A number read with the wrong decimal mark is worse than a rejected file, so the decimal mark is
decided once for the whole file, and a file that leaves it in doubt is rejected with the reason.
Messages name the file when given its name, and otherwise call it "The trace".
"""

import codecs
import csv
import io
import re

DELIMITERS = (",", ";", "\t")
SAVE_AS_UTF8 = "Save it as CSV UTF-8 and import it again."
# At most one decimal mark. The digits after it sit inside the optional group, so a long run of digits that ends
# in a letter fails in linear time: \d+[.,]?\d* tried every split of the run first.
NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?")
AMBIGUOUS_COMMA = re.compile(r"[+-]?(?!0,)\d{1,3},\d{3}")  # 1,234 could be 1234 or 1.234


def decode(raw, name=None):
    """Decode a recording, or say how to save it so that it can be read (review finding SC-03)."""
    subject = name or "The trace"
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):  # Excel's "Unicode Text" format
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            raise ValueError(f"{subject} is not valid UTF-16 text. {SAVE_AS_UTF8}") from None
    if b"\x00" in raw[:4096]:
        raise ValueError(
            f"{subject} looks like UTF-16 text without a byte-order mark. {SAVE_AS_UTF8}"
        )
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(
            f"{subject} is not UTF-8 text: byte {error.start + 1} is 0x{raw[error.start]:02X}, which "
            f"suggests a Windows code page. {SAVE_AS_UTF8}"
        ) from None


def read_header(text, accepts):
    """A CSV reader past the header row, with its delimiter and stripped column names.

    The header row is the first row with a non-blank cell, and the delimiter is the first of comma,
    semicolon and tab for which accepts(names) is true. Without one, the reader and delimiter are
    None and the names are the header row as split by the delimiter that gives the most columns.
    """
    widest = []
    for delimiter in DELIMITERS:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        try:
            header = next((row for row in reader if any(cell.strip() for cell in row)), [])
        except csv.Error:
            continue
        names = [cell.strip() for cell in header]
        if accepts(names):
            return reader, delimiter, names
        widest = max(widest, names, key=len)
    return None, None, widest


def uses_decimal_comma(delimiter, rows, columns, name=None):
    """Whether a recording writes decimal commas, decided once for the whole file.

    A comma-separated file uses decimal points. For a file separated by semicolons or tabs, rows is
    a second reader past the header row, and only numbers in columns, a sequence of (name, index)
    pairs, count. Such a file that mixes '.' and ',' is rejected: beside decimal commas, 1.234 most
    likely means 1234 (review finding SC-17). Otherwise every comma in a semicolon-separated file is
    a decimal mark. A tab-separated file, such as Excel's Unicode Text export, has the Windows
    decimal mark, such as 21,5 in German or French (review finding SC-10). In it a '.' shows a
    decimal point, and a comma shows a decimal comma unless it could also separate thousands: it can
    in 1,234, but not in 21,5, 1,2345 or 0,125. A tab-separated file whose only commas are like
    1,234 is rejected.
    """
    if delimiter == ",":
        return False  # a decimal comma would separate the columns
    point = comma = ambiguous = None
    proven = False
    try:
        for row in rows:
            for column, index in columns:
                cell = row[index].strip() if index < len(row) else ""
                if not NUMBER.fullmatch(cell):
                    continue  # the importer rejects it, whatever the decimal mark
                if "." in cell:
                    point = point or (rows.line_num, cell)
                elif "," in cell:
                    comma = comma or (rows.line_num, cell)
                    if not AMBIGUOUS_COMMA.fullmatch(cell):
                        proven = True
                    elif not ambiguous:
                        ambiguous = rows.line_num, column, cell
    except csv.Error:
        pass  # the importer reports the line that cannot be read
    if point and comma:
        (line, first), (later, second) = sorted((point, comma), key=lambda found: found[0])
        raise ValueError(
            f"{name or 'The trace'} mixes '.' and ',' in its numbers: '{first}' on CSV line {line} and "
            f"'{second}' on CSV line {later}. Use one decimal mark throughout, without thousands "
            "separators."
        )
    if delimiter == ";":
        return True
    if ambiguous and not proven:
        line, column, cell = ambiguous
        place = f"CSV line {line} of {name}" if name else f"CSV line {line}"
        raise ValueError(
            f"On {place}, {column} is '{cell}', which could mean {cell.replace(',', '')} or "
            f"{cell.replace(',', '.')}. Remove any thousands separators. If the comma is the decimal "
            "mark, save the file with semicolons as the separator."
        )
    return proven


def reading(cell, decimal_comma):
    """The number in a cell, whose one comma, if the file writes decimal commas, is its decimal mark."""
    text = cell.strip()
    if decimal_comma and text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    return float(text)
