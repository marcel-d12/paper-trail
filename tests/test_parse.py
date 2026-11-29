from decimal import Decimal

from engine.parse import html_text_lines, parse_decimal, parse_record_csv, pick_date_format, split_account, unique_names


def test_preamble_header_rows_and_footer_keep_physical_lines():
    text = 'Record,Demo list\r\nSource,"Example, Inc."\r\n\r\nID,Name,Amount\r\nA1,"Two\nlines",1.00\r\nA2,Plain,2.00\r\nTotal,3.00\r\n'
    rec = parse_record_csv(text)
    assert rec.meta == [(1, "Record", "Demo list"), (2, "Source", "Example, Inc.")]
    assert rec.header == ["ID", "Name", "Amount"] and rec.header_line == 4
    assert rec.rows == [(6, ["A1", "Two\nlines", "1.00"]), (7, ["A2", "Plain", "2.00"])]
    assert rec.footer == [(8, ["Total", "3.00"])]


def test_file_without_preamble_skips_blank_lines():
    rec = parse_record_csv("a,b,c\n1,2,3\n\n4,5,6\n")
    assert rec.meta == [] and rec.header == ["a", "b", "c"]
    assert rec.rows == [(2, ["1", "2", "3"]), (4, ["4", "5", "6"])]


def test_account_split_uses_the_chart_and_prefers_the_longest_code():
    chart = {"TOOL 001": "Tools", "TOOL ADJ 001": "Tool variance", "X 1": "Ex"}
    assert split_account("Some prefix TOOL 001 Tools", chart) == ("Some prefix", "TOOL 001", "Tools")
    assert split_account("TOOL ADJ 001 Tool variance", chart) == ("", "TOOL ADJ 001", "Tool variance")
    assert split_account("Unknown 9", chart) == ("", "Unknown 9", "")
    assert split_account("BOX 10 Boxes", chart) == ("", "BOX 10 Boxes", "")  # "X 1" must not match inside "BOX 10"


def test_amounts_dates_names_and_html():
    assert parse_decimal("1,234.56") == Decimal("1234.56") and parse_decimal("1.234,56") == Decimal("1234.56")
    assert parse_decimal("12,5") == Decimal("12.5") and parse_decimal("") is None and parse_decimal("(3.00)") == Decimal("-3.00")
    assert pick_date_format(["01/31/2030", "02/01/2030"]) == ("%m/%d/%Y", 1.0)
    assert pick_date_format(["31.01.2030"])[0] == "%d.%m.%Y"
    assert unique_names(["Entry number", "Line ID", "line id", "2nd"]) == ["entry_number", "line_id", "line_id_2", "c_2nd"]
    assert html_text_lines("<html><head><style>x{}</style></head>\n<body><p>One</p>\n<p>Two\nthree</p></body></html>") == [
        (2, "One"), (3, "Two"), (4, "three")]


def test_words_that_python_reads_as_numbers_are_not_amounts():
    """'NaN' or 'Infinity' in a cell would become a number that cannot be compared: a claim line against a receipt
    would raise in the middle of an answer. They are words, so the amount is unknown."""
    from engine import parse
    for word in ("NaN", "nan", "Infinity", "-Infinity", "inf", "sNaN"):
        assert parse.parse_decimal(word) is None
    assert str(parse.parse_decimal("1,234.56")) == "1234.56" and str(parse.parse_decimal("(12.50)")) == "-12.50"
