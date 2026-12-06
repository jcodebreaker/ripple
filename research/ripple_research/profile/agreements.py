import re
from collections.abc import Sequence
from dataclasses import dataclass

from ripple_contracts.names import AliasEntry, Mention, resolve_mentions
from ripple_research.profile.templates import sentence_spans
from ripple_research.text.dates import MONTH

MARKER = re.compile(r"\b(?:entered into|terminat\w*)\b", re.IGNORECASE)
QUOTES = str.maketrans({0x201C: '"', 0x201D: '"', 0x2018: "'", 0x2019: "'"})
DATE = rf"(?:(?:on|effective(?: as of)?) (?:{MONTH})\.? \d{{1,2}}, (?:19|20)\d\d, )?"
OWNER = r'(?:@o@(?:,? \((?:the )?"(?:company|@o@)"\))?|the company|we)'
US = r"(?:@o@|the company|us)"
PARTY = r'@x@(?:,? \((?:the )?"@x@"\))?'
KIND = (
    r"(?:supply|purchase|sales|wafer supply|foundry services|foundry|manufacturing services"
    r"|manufacturing|capacity reservation|procurement|prepayment|product purchase)"
)
MODIFIERS = (
    r"(?:(?:new|long-term|multi-year|multiyear|master|definitive|amended and restated"
    r"|strategic) )*"
)
NOUN = rf'(?:an? |the |its |our )?{MODIFIERS}{KIND} agreement(?: \(the "[a-z -]{{1,40}}"\))?'
WHICH = r",? (?:pursuant to|under) which"
MODAL = r"(?:will|shall|agreed to|has agreed to|agrees to)"
PRODUCT = (
    r"(?:wafers|chips|silicon|semiconductors|components|memory|substrates|packaging"
    r"|assembly and test services|assembly services|test services|foundry services"
    r"|manufacturing services|equipment|systems|servers|switches|modules|software"
    r"|cloud services|products)"
)
PRODUCT_KIND = (
    r"(?:advanced|custom|semiconductor|memory|networking|switching|optical|server|storage"
    r"|data center|ai|compute|high-bandwidth|packaging|lithography|wafer|network) "
)
ITEM = rf"(?:(?:certain|specified|additional) )?(?:{PRODUCT_KIND}){{0,2}}{PRODUCT}"
GOODS = rf" {ITEM}(?:(?:,| and|, and) {ITEM})*"
TERM = r"(?:,? (?:over|for) (?:a|an|the) (?:initial )?(?:period|term) of [a-z0-9() -]{1,30})?"
ENTERED = rf"{DATE}{OWNER} (?:has )?entered into {NOUN} with {PARTY}{WHICH}"
SELLS = r"(?:supply|sell|manufacture|provide)"
BUYS = r"(?:purchase|buy)"
AGREED = {
    "customer": (
        re.compile(rf"{ENTERED} {OWNER} {MODAL} {SELLS}{GOODS} (?:to|for) @x@{TERM}"),
        re.compile(rf"{ENTERED} @x@ {MODAL} {BUYS}{GOODS} from {US}{TERM}"),
    ),
    "supplier": (
        re.compile(rf"{ENTERED} @x@ {MODAL} {SELLS}{GOODS} (?:to|for) {US}{TERM}"),
        re.compile(rf"{ENTERED} {OWNER} {MODAL} {BUYS}{GOODS} from @x@{TERM}"),
    ),
}
ENDED = (
    re.compile(rf"{DATE}{OWNER} (?:terminated|gave notice to terminate) {NOUN} with {PARTY}"),
    re.compile(
        rf"{DATE}{OWNER} and {PARTY} (?:mutually )?(?:terminated|agreed to terminate) {NOUN}"
    ),
    re.compile(
        rf"{DATE}{NOUN} (?:by and )?between {OWNER} and {PARTY} (?:was|has been) terminated"
    ),
    re.compile(rf"{DATE}{PARTY} (?:terminated|gave notice to terminate) {NOUN} with {US}"),
)


@dataclass(frozen=True)
class Agreement:
    entity_id: str
    relation: str | None
    span: tuple[int, int]
    via_subsidiary: bool


def _skeleton(sentence: str, mentions: Sequence[Mention], owner_id: str) -> str:
    pieces: list[str] = []
    cursor = 0
    for mention in sorted(mentions, key=lambda m: m.span):
        pieces.append(sentence[cursor : mention.span[0]])
        pieces.append("@o@" if mention.entity_id == owner_id else "@x@")
        cursor = mention.span[1]
    pieces.append(sentence[cursor:])
    joined = re.sub(r"\s+", " ", "".join(pieces).translate(QUOTES)).strip()
    return joined.rstrip(".").strip().casefold()


def _relation(skeleton: str) -> tuple[bool, str | None] | None:
    for relation, templates in AGREED.items():
        if any(t.fullmatch(skeleton) for t in templates):
            return True, relation
    if any(t.fullmatch(skeleton) for t in ENDED):
        return False, None
    return None


def agreements(
    text: str, aliases: Sequence[AliasEntry], owner_id: str
) -> tuple[list[Agreement], list[Agreement]]:
    entered: list[Agreement] = []
    ended: list[Agreement] = []
    for start, end in sentence_spans(text, MARKER):
        sentence = text[start:end]
        mentions = resolve_mentions(sentence, aliases)
        parties = {m.entity_id for m in mentions if m.entity_id != owner_id}
        if len(parties) != 1:
            continue
        found = _relation(_skeleton(sentence, mentions, owner_id))
        if found is None:
            continue
        party = next(m for m in mentions if m.entity_id != owner_id)
        span = (start + len(sentence) - len(sentence.lstrip()), start + len(sentence.rstrip()))
        agreement = Agreement(party.entity_id, found[1], span, party.via_subsidiary)
        (entered if found[0] else ended).append(agreement)
    return entered, ended
