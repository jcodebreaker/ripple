import json
import re
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ripple_contracts import names
from ripple_contracts.enums import ExposureBasis, ShockClass
from ripple_contracts.errors import ValidationFailed
from ripple_contracts.evidence import find_span, normalise
from ripple_contracts.models import Document
from ripple_data.build import SEED_DIR
from ripple_data.doc_ids import make_document
from ripple_data.errors import SeedInvalidError
from ripple_data.kb.store import SqliteKB
from ripple_data.seeding.files import EDGES_FILE, EVENTS_FILE, SeedFiles
from ripple_data.seeding.load import load_seed
from ripple_data.seeding.numbers import percent_fractions, quote_supports
from ripple_data.seeding.snapshot import snapshot_seed, trim
from ripple_data.seeding.verify import verify_seed

type Mutate = Callable[[dict[str, object]], None]

LEFT, RIGHT, APOS, NBSP = chr(0x201C), chr(0x201D), chr(0x2019), chr(0xA0)


@pytest.fixture(scope="module")
def committed() -> SeedFiles:
    return SeedFiles(SEED_DIR)


def test_committed_seed_verifies(committed: SeedFiles) -> None:
    report = verify_seed(committed)
    assert report.problems == []
    assert report.counts["entities"] >= 42
    assert 130 <= report.counts["edges"] <= 170
    assert report.counts["events"] >= 27
    assert report.ok
    assert any("column mapping" in p for p in report.pending)
    assert any("not named in the quote" in p for p in report.pending)
    assert not any("aapl>amkr" in p for p in report.pending)


def test_every_edge_quote_sits_in_its_snapshot(committed: SeedFiles) -> None:
    texts = {d.url: committed.text(d.sha256 or "") for d in committed.documents()}
    for edge in committed.edges():
        assert edge.claims
        for claim in edge.claims:
            assert find_span(texts[claim.doc_url], claim.quote) is not None
            if edge.exposure_basis == ExposureBasis.CLASS_PRIOR:
                assert edge.inferred


def _copy_seed(tmp_path: Path) -> SeedFiles:
    target = tmp_path / "seed"
    shutil.copytree(SEED_DIR, target)
    return SeedFiles(target)


def _mutate_line(path: Path, index: int, mutate: Mutate) -> None:
    lines = path.read_text("utf-8").splitlines()
    record = json.loads(lines[index])
    mutate(record)
    lines[index] = json.dumps(record)
    path.write_text("\n".join(lines) + "\n", "utf-8")


def _first_index(path: Path, test: Callable[[dict[str, object]], bool]) -> int:
    lines = path.read_text("utf-8").splitlines()
    return next(i for i, line in enumerate(lines) if test(json.loads(line)))


def _claims(record: dict[str, object]) -> list[dict[str, object]]:
    claims = record["claims"]
    assert isinstance(claims, list)
    return claims


def _break_quote(record: dict[str, object]) -> None:
    _claims(record)[0]["quote"] = "This sentence is not in any filing at all."


def _break_value(record: dict[str, object]) -> None:
    _claims(record)[0]["value"] = 0.77
    record["exposure_mean"] = 0.77


def _break_prior(record: dict[str, object]) -> None:
    record["exposure_mean"] = 0.33
    record["inferred"] = False


def _short_quote(record: dict[str, object]) -> None:
    _claims(record)[0]["quote"] = "Apple"


def _no_claims(record: dict[str, object]) -> None:
    record["claims"] = []


@pytest.mark.parametrize(
    ("basis", "mutate", "fragment"),
    [
        ("class_prior", _break_quote, "quote not found"),
        ("disclosed", _break_value, "not found in its quote"),
        ("class_prior", _break_prior, "differ from prior row"),
        ("class_prior", _short_quote, "quote length"),
        ("class_prior", _no_claims, "no evidence"),
    ],
)
def test_verifier_catches_broken_edges(
    tmp_path: Path, basis: str, mutate: Mutate, fragment: str
) -> None:
    files = _copy_seed(tmp_path)
    path = files.root / EDGES_FILE
    index = _first_index(
        path,
        lambda r: (
            r["exposure_basis"] == basis and not r["inferred"]
            if basis == "disclosed"
            else r["exposure_basis"] == basis
        ),
    )
    _mutate_line(path, index, mutate)
    report = verify_seed(files)
    assert any(fragment in p for p in report.problems), report.problems


def test_verifier_checks_anonymised_and_derived_rules(tmp_path: Path) -> None:
    files = _copy_seed(tmp_path)
    path = files.root / EDGES_FILE
    anonymised = _first_index(path, lambda r: r["prior"] == "anonymised_customer")

    def loosen(record: dict[str, object]) -> None:
        record["p_exists"] = 0.95
        record["derivation"] = None
        record["claims"] = _claims(record)[:1]

    _mutate_line(path, anonymised, loosen)
    disclosed = _first_index(
        path, lambda r: r["exposure_basis"] == "disclosed" and r["prior"] is None
    )

    def derive(record: dict[str, object]) -> None:
        record["exposure_basis"] = "derived"

    _mutate_line(path, disclosed, derive)
    problems = verify_seed(files).problems
    assert any("p_exists outside" in p for p in problems)
    assert any("explain the match" in p for p in problems)
    assert any("edge_exists claim naming it" in p for p in problems)
    assert any("derived edge" in p for p in problems)


def test_verifier_checks_events_and_documents(tmp_path: Path) -> None:
    files = _copy_seed(tmp_path)
    path = files.root / EVENTS_FILE
    lines = path.read_text("utf-8").splitlines()
    kept = [line for line in lines if json.loads(line)["shock_class"] != "customer_spend_cut"]
    broken = json.loads(kept[0])
    broken["features"] = {"onset": "sometimes"}
    broken["entity_id"] = "nobody"
    kept[0] = json.dumps(broken)
    kept.append(kept[1])
    path.write_text("\n".join(kept) + "\n", "utf-8")
    first_doc = files.documents()[0]
    (files.docs_dir / f"{first_doc.sha256}.txt").write_text("tampered", "utf-8")
    problems = verify_seed(files).problems
    assert any("customer_spend_cut events" in p for p in problems)
    assert any("do not match the schema" in p for p in problems)
    assert any("outside the universe" in p for p in problems)
    assert any("duplicate event ids" in p for p in problems)
    assert any("does not match its sha256" in p for p in problems)


def test_numbers_and_normalisation() -> None:
    assert percent_fractions("accounted for 25%, 22% and 19% of net revenue") == [0.19, 0.22, 0.25]
    assert quote_supports("Customer A 13 percent of revenue", 0.13)
    assert not quote_supports("(x) 22 % 21 % 22 % Customer (y) 20 20 19", 0.2)
    assert not quote_supports("revenue rose 12% to $20 billion in 2024", 0.2)
    assert not quote_supports("no figures here at all", 0.1)
    assert not quote_supports("1,234 units shipped", 0.1)
    assert normalise(f"  {LEFT}Quoted{RIGHT}   Text{NBSP}here ") == '"quoted" text here'
    assert find_span(f"Alpha  {APOS}beta{APOS}\n gamma", "'BETA' gamma") == (7, 20)


def test_loader_builds_the_graph_and_is_idempotent(tmp_path: Path, committed: SeedFiles) -> None:
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    first = load_seed(kb, committed)
    assert first.entities == len(committed.entities()) >= 42
    assert first.edges == len(committed.edges())
    second = load_seed(kb, committed)
    assert second.edges == 0
    ids = [e.entity_id for e in kb.list_entities()]
    current = kb.edges_between(ids)
    assert 130 <= len(current) <= 170
    assert len({e.edge_id for e in current}) == len(current)
    for edge in current[:20]:
        for evidence in kb.evidence(edge.evidence_ids):
            text = kb.document_text(evidence.claim.doc_id)
            span = text[evidence.claim.span_start : evidence.claim.span_end]
            assert normalise(span) == normalise(evidence.claim.quote)
    disclosed = [e for e in current if e.exposure_basis == ExposureBasis.DISCLOSED]
    assert all(e.exposure_n_eff > 2 for e in disclosed)
    assert len(kb.events(ShockClass.KEY_PERSON_DEPARTURE)) >= 15
    kb.close()


def test_loader_refuses_an_invalid_seed(tmp_path: Path) -> None:
    files = _copy_seed(tmp_path)
    path = files.root / EDGES_FILE
    _mutate_line(path, 0, _break_quote)
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    with pytest.raises(SeedInvalidError):
        load_seed(kb, files)
    kb.close()


def test_trim_keeps_quotes_with_context() -> None:
    text = "x" * 5000 + " first quote here " + "y" * 6000 + " second quote here " + "z" * 100
    trimmed = trim(text, ["first quote here", "second quote here"], "u")
    assert "first quote here" in trimmed
    assert "second quote here" in trimmed
    assert "[...]" in trimmed
    assert len(trimmed) < len(text)
    with pytest.raises(ValidationFailed):
        trim(text, ["missing words"], "u")


async def test_snapshot_rewrites_documents(tmp_path: Path) -> None:
    files = _copy_seed(tmp_path)
    full = {d.url: files.text(d.sha256 or "") for d in files.documents()}
    stray = files.docs_dir / "orphan.txt"
    stray.write_text("old", "utf-8")

    async def fetch(url: str) -> tuple[Document, str]:
        text = "Header text. " + full[url] + " Footer text."
        document = make_document(
            url=url,
            text=text,
            title="t",
            publisher="p",
            form_type=None,
            tier=files.documents()[0].tier,
            published_at=None,
            fetched_at=datetime(2026, 12, 4, tzinfo=UTC),
            docs_dir=files.docs_dir,
        )
        return document, text

    documents = await snapshot_seed(files, fetch)
    assert len(documents) == len(full)
    assert not stray.exists()
    assert verify_seed(files).ok


def test_no_seed_name_is_shared_or_sits_inside_another_company_name(
    committed: SeedFiles,
) -> None:
    owners: dict[str, set[str]] = {}
    for alias in names.seed_aliases(committed.entities()):
        owners.setdefault(normalise(alias.text), set()).add(alias.entity_id)
    shared = sorted(name for name, ids in owners.items() if len(ids) > 1)
    nested = sorted(
        (inner, outer)
        for inner, ids in owners.items()
        for outer, others in owners.items()
        if ids != others and re.search(rf"(?<!\w){re.escape(inner)}(?!\w)", outer)
    )
    assert shared == []
    assert nested == []
