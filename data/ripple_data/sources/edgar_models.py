from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class Loose(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class SearchSource(Loose):
    ciks: list[str] = []
    display_names: list[str] = []
    file_date: date
    form: str
    adsh: str
    period_ending: str | None = None


class SearchHit(Loose):
    id: str = Field(alias="_id")
    source: SearchSource = Field(alias="_source")


class SearchHits(Loose):
    hits: list[SearchHit] = []


class SearchResponse(Loose):
    hits: SearchHits


class RecentFilings(Loose):
    accession_number: list[str] = Field(alias="accessionNumber")
    filing_date: list[str] = Field(alias="filingDate")
    report_date: list[str] = Field(alias="reportDate")
    form: list[str]
    primary_document: list[str] = Field(alias="primaryDocument")
    items: list[str] = []
    primary_doc_description: list[str] = Field(default=[], alias="primaryDocDescription")


class FilingsBlock(Loose):
    recent: RecentFilings


class Submissions(Loose):
    cik: str
    name: str
    sic: str = ""
    sic_description: str = Field(default="", alias="sicDescription")
    filings: FilingsBlock
