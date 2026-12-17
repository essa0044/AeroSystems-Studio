"""Direct tests of the shared bench-CSV reader (review findings SC-03, SC-10, SC-16 and SC-17).

The module was covered only through the trade-study and measured-battery importers. These tests call it
directly, with each number written with its unit in the column name.
"""

import csv
import io
import time
import unittest

from aerostudio import csv_import
from aerostudio.csv_import import decode, read_header, reading, uses_decimal_comma

COLUMNS = (("temp_c", 1),)


def accepts_time_and_temperature(names):
    return names[:2] == ["time_s", "temp_c"]


def decimal_comma(delimiter, body, columns=COLUMNS, name=None):
    """uses_decimal_comma for the rows of body, which follows the header row."""
    return uses_decimal_comma(
        delimiter, csv.reader(io.StringIO(body, newline=""), delimiter=delimiter), columns, name
    )


class DecodeTests(unittest.TestCase):
    def test_utf8_with_and_without_a_byte_order_mark(self):
        self.assertEqual(
            decode("time_s,temp_c\n0,21.5\n".encode("utf-8")), "time_s,temp_c\n0,21.5\n"
        )
        self.assertEqual(decode(b"\xef\xbb\xbftime_s,temp_c"), "time_s,temp_c")  # BOM removed

    def test_utf16_with_a_byte_order_mark_in_either_byte_order(self):
        # Excel's "Unicode Text" is UTF-16 little-endian with a BOM and tab separators.
        self.assertEqual(
            decode("time_s\ttemp_c\n0\t21,5".encode("utf-16")), "time_s\ttemp_c\n0\t21,5"
        )
        self.assertEqual(decode(b"\xfe\xff\x00t\x00_\x00s"), "t_s")  # big-endian

    def test_empty_input_decodes_to_empty_text(self):
        self.assertEqual(decode(b""), "")
        self.assertEqual(decode(b"\xff\xfe"), "")  # a BOM and nothing else

    def test_truncated_utf16_is_rejected_with_how_to_save_it(self):
        with self.assertRaises(ValueError) as caught:
            decode(b"\xff\xfeh")  # half a code unit
        self.assertEqual(
            str(caught.exception),
            "The trace is not valid UTF-16 text. Save it as CSV UTF-8 and import it again.",
        )

    def test_utf16_without_a_byte_order_mark_is_recognised_by_its_nul_bytes(self):
        with self.assertRaises(ValueError) as caught:
            decode(b"t\x00_\x00s\x00")
        self.assertEqual(
            str(caught.exception),
            "The trace looks like UTF-16 text without a byte-order mark. "
            f"{csv_import.SAVE_AS_UTF8}",
        )

    def test_windows_code_page_names_the_byte_that_fails(self):
        # 0xE9 is "é" in Windows-1252; it is the fourth byte of "café".
        with self.assertRaises(ValueError) as caught:
            decode(b"caf\xe9")
        self.assertEqual(
            str(caught.exception),
            "The trace is not UTF-8 text: byte 4 is 0xE9, which suggests a "
            f"Windows code page. {csv_import.SAVE_AS_UTF8}",
        )

    def test_messages_name_the_file_when_given_its_name(self):
        for raw in (b"caf\xe9", b"\xff\xfeh", b"a\x00b\x00"):
            with self.subTest(raw=raw), self.assertRaises(ValueError) as caught:
                decode(raw, "bench.csv")
            self.assertTrue(str(caught.exception).startswith("bench.csv "), str(caught.exception))
            self.assertNotIn("The trace", str(caught.exception))


class ReadHeaderTests(unittest.TestCase):
    def test_each_delimiter_is_found_in_turn(self):
        for delimiter in csv_import.DELIMITERS:
            with self.subTest(delimiter=delimiter):
                text = delimiter.join(("time_s", "temp_c")) + f"\n0{delimiter}21\n"
                reader, found, names = read_header(text, accepts_time_and_temperature)
                self.assertEqual(found, delimiter)
                self.assertEqual(names, ["time_s", "temp_c"])
                self.assertEqual(
                    next(reader), ["0", "21"]
                )  # the reader is positioned past the header

    def test_blank_lines_before_the_header_and_padding_in_names_are_skipped(self):
        reader, delimiter, names = read_header(
            "\n ; \n time_s ; temp_c \n0;21\n", accepts_time_and_temperature
        )
        self.assertEqual((delimiter, names), (";", ["time_s", "temp_c"]))
        self.assertEqual(next(reader), ["0", "21"])

    def test_the_first_accepted_delimiter_wins(self):
        # A comma header also splits as one cell by semicolon; accepts() alone decides, in comma, semicolon,
        # tab order.
        seen = []

        def accepts(names):
            seen.append(len(names))
            return len(names) == 2

        _, delimiter, _ = read_header("a;b\n", accepts)
        self.assertEqual(delimiter, ";")
        self.assertEqual(
            seen, [1, 2]
        )  # comma gave one column, semicolon two, and tab was never tried

    def test_nothing_accepted_returns_the_widest_header(self):
        reader, delimiter, names = read_header("x;y;z\n1;2;3\n", lambda names: False)
        self.assertIsNone(reader)
        self.assertIsNone(delimiter)
        self.assertEqual(names, ["x", "y", "z"])

    def test_empty_and_blank_text_give_no_names(self):
        for text in ("", "\n\n", "  \n \n"):
            with self.subTest(text=text):
                self.assertEqual(read_header(text, lambda names: False), (None, None, []))

    def test_a_header_the_csv_module_cannot_parse_is_skipped_not_raised(self):
        # A closing quote followed by more text is an error in strict mode, for every delimiter.
        self.assertEqual(read_header('"time_s"x,temp_c\n', lambda names: True), (None, None, []))


class DecimalCommaTests(unittest.TestCase):
    def test_a_comma_separated_file_never_uses_decimal_commas(self):
        self.assertFalse(decimal_comma(",", "0,21.5\n"))
        self.assertFalse(decimal_comma(",", "0,21,5\n"))  # the extra cell is the importer's problem

    def test_semicolon_files_use_decimal_commas_whatever_they_hold(self):
        self.assertTrue(decimal_comma(";", "0;21,5\n"))
        self.assertTrue(decimal_comma(";", "0;21\n"))  # no decimal mark at all
        self.assertTrue(
            decimal_comma(";", "0;n/a\n")
        )  # cells that are not numbers are left to the importer

    def test_tab_files_with_points_or_integers_do_not(self):
        self.assertFalse(decimal_comma("\t", "0\t21.5\n"))
        self.assertFalse(decimal_comma("\t", "0\t21\n"))

    def test_tab_files_with_unambiguous_commas_use_decimal_commas(self):
        # 21,5 has one digit after the comma, 1,2345 has four and 0,125 starts with 0, so none can be thousands.
        for cell in ("21,5", "1,2345", "0,125", "-0,5", "12,25"):
            with self.subTest(cell=cell):
                self.assertTrue(decimal_comma("\t", f"0\t{cell}\n"))

    def test_one_unambiguous_comma_settles_an_ambiguous_one(self):
        self.assertTrue(decimal_comma("\t", "0\t1,234\n1\t0,5\n"))

    def test_only_the_named_columns_count(self):
        # Column 0 holds 1.5 and column 1 holds 21,5, but only column 1 is asked about.
        self.assertTrue(decimal_comma("\t", "1.5\t21,5\n"))
        self.assertFalse(decimal_comma("\t", "1.5\t21.5\n"))
        self.assertFalse(decimal_comma("\t", "1,5\t21.5\n"))

    def test_short_rows_and_non_numbers_are_ignored(self):
        self.assertTrue(decimal_comma("\t", "0\n1\t\n2\tn/a\n3\t21,5\n"))

    def test_a_long_cell_that_is_not_a_number_is_skipped_promptly(self):
        # NUMBER was \d+[.,]?\d*, which tried every split of a run of digits before it failed on the last
        # character: 8,000 digits took 0.9 s and 20,000 about 6 s (found by tests/test_fuzz_readers.py).
        for delimiter in (";", "\t"):
            with self.subTest(delimiter=delimiter):
                start = time.perf_counter()
                self.assertTrue(
                    decimal_comma(delimiter, f"0{delimiter}{'9' * 20_000}x\n1{delimiter}21,5\n")
                )
                self.assertLess(time.perf_counter() - start, 0.5)

    def test_the_number_pattern_accepts_one_decimal_mark_at_most(self):
        for cell in ("21", "21,5", "21.5", "21.", ".5", ",5", "-1,5e3", "+2E-4", "5,"):
            with self.subTest(cell=cell):
                self.assertTrue(csv_import.NUMBER.fullmatch(cell))
        for cell in ("1.2.3", "1,2,3", "1.2,3", ".", ",", "e5", "1e", "9" * 50 + "x", ""):
            with self.subTest(cell=cell):
                self.assertFalse(csv_import.NUMBER.fullmatch(cell))

    def test_mixing_point_and_comma_is_rejected_naming_both_lines(self):
        for delimiter in (";", "\t"):
            with self.subTest(delimiter=repr(delimiter)), self.assertRaises(ValueError) as caught:
                decimal_comma(delimiter, f"0{delimiter}21.5\n1{delimiter}22,5\n")
            self.assertEqual(
                str(caught.exception),
                "The trace mixes '.' and ',' in its numbers: '21.5' on CSV line 1 and '22,5' on CSV "
                "line 2. Use one decimal mark throughout, without thousands separators.",
            )

    def test_the_mixed_message_lists_the_earlier_line_first_and_names_the_file(self):
        with self.assertRaises(ValueError) as caught:
            decimal_comma(";", "0;22,5\n1;21.5\n", name="bench.csv")
        self.assertEqual(
            str(caught.exception),
            "bench.csv mixes '.' and ',' in its numbers: '22,5' on CSV line 1 and '21.5' on CSV line "
            "2. Use one decimal mark throughout, without thousands separators.",
        )

    def test_a_thousands_looking_comma_beside_a_point_is_mixed(self):
        with self.assertRaises(ValueError) as caught:
            decimal_comma("\t", "0\t1,234\n1\t1.5\n")
        self.assertIn("mixes '.' and ','", str(caught.exception))

    def test_a_tab_file_whose_only_commas_could_be_thousands_is_rejected(self):
        # DELIBERATE, PINNED behaviour that PR #4 left open: 4,125 could be 4125 or 4.125, and a wrong guess is worse
        # than a rejected file, so a tab-separated file with no other evidence is refused with the reason.
        with self.assertRaises(ValueError) as caught:
            decimal_comma("\t", "0\t4,125\n")
        self.assertEqual(
            str(caught.exception),
            "On CSV line 1, temp_c is '4,125', which could mean 4125 or 4.125. Remove any thousands "
            "separators. If the comma is the decimal mark, save the file with semicolons as the "
            "separator.",
        )

    def test_the_ambiguous_comma_message_names_the_file_and_the_first_such_line(self):
        with self.assertRaises(ValueError) as caught:
            decimal_comma("\t", "0\t21\n1\t1,234\n2\t5,678\n", name="bench.csv")
        self.assertTrue(
            str(caught.exception).startswith(
                "On CSV line 2 of bench.csv, temp_c is '1,234', which could mean 1234 or 1.234."
            )
        )

    def test_the_ambiguous_pattern_boundaries(self):
        pattern = csv_import.AMBIGUOUS_COMMA
        for cell in ("1,234", "12,345", "123,456", "-1,234", "+9,999"):
            self.assertTrue(pattern.fullmatch(cell), cell)
        for cell in ("0,125", "21,5", "1,2345", "1234,567", "1,23", "1.234"):
            self.assertFalse(pattern.fullmatch(cell), cell)

    def test_european_thousands_separators_are_read_as_decimals_in_semicolon_files(self):
        # DELIBERATE, PINNED current behaviour that PR #4 left open: in a semicolon file every comma is a decimal
        # mark and a '.' is just a decimal point, so 1.234 is read as 1.234 (one point two three four) and not as
        # the European thousands figure 1234. The file is accepted because it does not mix the two marks.
        self.assertTrue(decimal_comma(";", "0;1.234\n1;2.345\n"))
        self.assertEqual(reading("1.234", True), 1.234)

    def test_european_thousands_separators_are_read_as_decimals_in_tab_files(self):
        # DELIBERATE, PINNED current behaviour: a tab file with '.' only is a point-decimal file, so 1.234 is
        # read as 1.234, never as 1234.
        self.assertFalse(decimal_comma("\t", "0\t1.234\n1\t2.345\n"))
        self.assertEqual(reading("1.234", False), 1.234)

    def test_a_line_the_csv_module_cannot_read_stops_the_scan_quietly(self):
        # The importer reports the bad line itself; this scan must not raise on it.
        rows = csv.reader(io.StringIO('0\t"21,5"x\n1\t22,5\n'), delimiter="\t", strict=True)
        self.assertFalse(uses_decimal_comma("\t", rows, COLUMNS))


class ReadingTests(unittest.TestCase):
    def test_points_and_integers_read_as_they_are(self):
        for decimal in (False, True):
            with self.subTest(decimal_comma=decimal):
                self.assertEqual(reading("21.5", decimal), 21.5)
                self.assertEqual(reading(" 21 ", decimal), 21.0)
                self.assertEqual(reading("-3e2", decimal), -300.0)

    def test_a_single_comma_is_the_decimal_mark_only_when_the_file_says_so(self):
        self.assertEqual(reading("21,5", True), 21.5)
        self.assertEqual(reading("1,5e3", True), 1500.0)
        self.assertEqual(reading("1,234", True), 1.234)  # read as 1.234, not 1234
        with self.assertRaises(ValueError):
            reading("21,5", False)

    def test_other_cells_raise_value_error(self):
        for cell, decimal in (
            ("1,5,5", True),
            ("1.5,5", True),
            ("1,5.5", True),
            ("abc", True),
            ("", True),
            ("  ", False),
        ):
            with self.subTest(cell=cell), self.assertRaises(ValueError):
                reading(cell, decimal)

    def test_python_float_spellings_pass_through(self):
        # float() accepts these, so reading() does too; the importers reject non-finite values afterwards.
        self.assertTrue(reading("nan", False) != reading("nan", False))
        self.assertEqual(reading("inf", True), float("inf"))


if __name__ == "__main__":
    unittest.main()
