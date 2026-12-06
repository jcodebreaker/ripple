import pytest

from ripple_data.seeding.redact import REDACTED, personal_data, redact

R = REDACTED
CLOSING = "A long closing paragraph that has nothing to do with the contact block at all."
CASES = [
    (
        "Our telephone number at that office is (886-3) 555-0123.",
        f"Our telephone number at that office is {R}.",
    ),
    ("Tel: 886-3-5550123", f"Tel: {R}"),
    ("Tel: +886-3-5550123", f"Tel: {R}"),
    ("Tel. +886 3 555 0123", f"Tel. {R}"),
    ("Mobile: 0912 555 018", f"Mobile: {R}"),
    ("Mobile: +82 10 5555 0101", f"Mobile: {R}"),
    ("Phone: +81-3-5555-0101", f"Phone: {R}"),
    ("Fax: 02 5555 0101", f"Fax: {R}"),
    ("T: 408.555.0100", f"T: {R}"),
    ("Phone (408) 555-0100", f"Phone {R}"),
    ("call 1-800-555-0100", f"call {R}"),
    ("call 1 800 555 0100", f"call {R}"),
    ("(886) 3 555 0123", R),
    ("+44 (0)20 7946 0958", R),
    ("dial +1 650\n555 0150 today", f"dial {R} today"),
    ("Media: Jane Doe", f"Media: {R}"),
    ("Media:\nJane Doe\njane.doe@example.com", f"Media:\n{R}\n{R}"),
    ("Investor Relations: John Smith, +1 408 555 0100", f"Investor Relations: {R}"),
    ("Contact: John Smith\n408-555-0100", f"Contact: {R}\n{R}"),
    (
        "Press Contact\nJane Roe\nExample Corporation\n+1-408-555-0142\njroe@example.com",
        f"Press Contact\n{R}\n{R}\n{R}\n{R}",
    ),
    (
        "Media Contacts:\n\nJane Roe\n\nVice President\n\n+886-3-555-0177\n\nNext paragraph",
        f"Media Contacts:\n\n{R}\n\n{R}\n\n{R}\n\nNext paragraph",
    ),
    ("jane dot doe at example dot com", R),
    ("jane.doe [at] example.com", R),
    (
        "For more information contact Jane Roe at 408-555-0100 or jroe@example.com.",
        f"For more information contact {R}",
    ),
    ("Investors\nAvery Sample\n+1-408-555-0188", f"Investors\n{R}\n{R}"),
    ("Investor Contact: Jane Roe (408) 555-0100", f"Investor Contact: {R}"),
    ("Jane Roe, Investor Relations, +1 408 555 0100", f"{R}, Investor Relations, {R}"),
    ("Jane Roe, Media Relations", f"{R}, Media Relations"),
    ("Tel:\u00a0+886\u00a03\u00a0555\u00a00123", f"Tel:\u00a0{R}"),
    ("call 408\u2013555\u20130100 now", f"call {R} now"),
    ("+1\u2011408\u2011555\u20110100", R),
    ("phone 408\u202f555\u202f0100", f"phone {R}"),
    ("(02) 9876 5432", R),
    ("Sydney office (02) 5550-0101", f"Sydney office {R}"),
    (
        "Write to someone.name@example.co.uk or call +1 408 555 0100, (408) 555-0199, "
        "408-555-0123 ext. 42.",
        f"Write to {R} or call {R}, {R}, {R} {R}.",
    ),
    (
        "Results were strong.\n\nMedia Contact: Pat Example\nExample Corp\n+1 650 555 0101\n"
        f"pat@example.com\n\n{CLOSING}",
        f"Results were strong.\n\nMedia Contact: {R}\n{R}\n{R}\n{R}\n\n{CLOSING}",
    ),
]
KEPT = [
    "On 2024-01-15 the company ...",
    "revenue of $1,234,567,890",
    "CUSIP 123456-78-9 and 2026 2025 2024",
    "PRESS RELEASE, BOARD ANNOUNCES CHANGES\nEXHIBIT 99.3\n+1 650 555 0101",
    "Revenue from each customer was as follows:\n2026 2025 2024\nCustomer (y) 20 20 19",
    "Investor Relations: see the website\nNothing personal here.",
    "Results were in line with sales at Apple dot levels",
    "Example Corp, Press release follows",
    "Note (12) 2026 2025 2024",
    "Fiscal years 2024\u20132026 and 2025\u20142026",
    "Revenue was $1,234.5 million on 2024-01-18, up 12.3-14.5% across 10-K items 1-1A.",
]


@pytest.mark.parametrize(("text", "expected"), CASES)
def test_shapes_are_redacted_and_stay_redacted(text: str, expected: str) -> None:
    cleaned = redact(text)
    assert cleaned == expected
    assert personal_data(cleaned) == []
    assert redact(cleaned) == cleaned


@pytest.mark.parametrize("text", KEPT)
def test_ordinary_text_is_kept(text: str) -> None:
    first_line = text.split("\n", 1)[0]
    assert redact(text).split("\n", 1)[0] == first_line
    assert redact(redact(text)) == redact(text)


def test_detection_matches_the_redaction() -> None:
    for text, _ in CASES:
        if "@" in text or any(c.isdigit() for c in text):
            assert personal_data(text), text
