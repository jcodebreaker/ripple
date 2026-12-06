import html
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from ripple_contracts.models import FilingMeta

EDGAR_ZONE = ZoneInfo("America/New_York")
INFO = r"{label}</div>\s*<div class=\"info\">([^<]*)<"
FORM_NAME = re.compile(r"id=\"formName\">\s*<strong>\s*(?:Form\s+)?([^<]+?)\s*</strong>")
COMPANY = re.compile(
    r"companyName\">\s*([^<]+?)\s*\(([^)]+)\)\s*<acronym[^>]*>CIK</acronym>:\s*<a[^>]*>\s*(\d{10})"
)
ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
HREF = re.compile(r"href=\"([^\"]+)\"")
REGISTRANT_ROLES = ("Filer", "Filed by", "Reporting")
PLACEHOLDER_TIME = time(0, 0)
UNTYPED = "untyped document"


@dataclass(frozen=True)
class Company:
    name: str
    role: str
    cik: str


def _info(page: str, label: str) -> str | None:
    found = re.search(INFO.format(label=label), page)
    return found.group(1).strip() if found else None


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def accepted_in(page: str) -> datetime | None:
    text = _info(page, "Accepted")
    try:
        moment = datetime.strptime(text or "", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    if moment.time() == PLACEHOLDER_TIME:
        return None
    return moment.replace(tzinfo=EDGAR_ZONE)


def filing_date_in(page: str) -> date | None:
    return _day(_info(page, "Filing Date"))


def companies_in(page: str) -> list[Company]:
    return [
        Company(html.unescape(name).strip(), role.strip(), cik)
        for name, role, cik in COMPANY.findall(page)
    ]


def registrant_of(companies: list[Company]) -> Company | None:
    for role in REGISTRANT_ROLES:
        found = next((c for c in companies if c.role == role), None)
        if found is not None:
            return found
    return companies[0] if companies else None


def _document_path(cell: str) -> str | None:
    found = HREF.search(cell)
    if found is None:
        return None
    href = html.unescape(found.group(1))
    return href.split("?doc=", 1)[-1] if "?doc=" in href else urlsplit(href).path


def document_type_in(page: str, url: str) -> str | None:
    wanted = urlsplit(url).path
    for row in ROW.findall(page):
        cells = CELL.findall(row)
        if len(cells) >= 4 and _document_path(cells[2]) == wanted:
            return _text(cells[3]) or _text(cells[1]) or UNTYPED
    return None


def documents_in(page: str) -> list[tuple[str, str, str]]:
    found: list[tuple[str, str, str]] = []
    for row in ROW.findall(page):
        cells = CELL.findall(row)
        path = _document_path(cells[2]) if len(cells) >= 4 else None
        if path is not None and path.startswith("/Archives/"):
            found.append((path, _text(cells[3]) or UNTYPED, _text(cells[1])))
    return found


def _text(cell: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", cell)).replace("\xa0", " ").strip()


def filing_meta_in(page: str, url: str) -> FilingMeta | None:
    form = FORM_NAME.search(page)
    filed = filing_date_in(page)
    registrant = registrant_of(companies_in(page))
    document_type = document_type_in(page, url)
    if form is None or filed is None or registrant is None or document_type is None:
        return None
    form_type = html.unescape(form.group(1)).strip()
    return FilingMeta(
        url=url,
        form_type=form_type,
        document_type=document_type,
        registrant_cik=registrant.cik,
        registrant_name=registrant.name,
        filed=filed,
        accepted_at=accepted_in(page),
        period_of_report=_day(_info(page, "Period of Report")),
    )
