# World event library

`events.json` is the hand-curated list of past world events that open-ended questions are compared against. Each row names one event, the first US trading session it could move, and one source that confirms the date. Code measures how the yardsticks moved after each event from locally stored prices; nothing price-derived is kept here.

The shape is `ripple_contracts.world.EventLibrary` (rows are `AnalogueEvent`), strict with unknown fields refused. `data/tests/test_world_events_seed.py` checks the file on its own: unique ids in sorted order, every `first_session` an NYSE trading day, quotes of 25 words or fewer, and every type, feature and yardstick from the closed lists.

## Fields

| Field | Meaning |
|---|---|
| `library_version` | Version of the whole file. A changed or removed row needs a new version; new rows are appended. |
| `event_id` | `snake_words_yyyy_mm`, where the month is the month the event became public. Rows are sorted by this id. |
| `name` | Short factual title, at most 80 characters. No blame, no advocacy, no adjectives about severity. |
| `event_type` | One of the ten closed types: `armed_conflict`, `strike_or_attack`, `sanctions`, `export_control`, `tariff`, `chokepoint_disruption`, `energy_supply_shock`, `financial_stress`, `political_transition`, `health_or_disaster`. |
| `features` | Every feature of that type, each with one allowed value from the per-type table fixed with the contracts model. They describe the event as it unfolded over the following weeks, not only the first day. |
| `first_session` | The first NYSE session after the event became public, as `YYYY-MM-DD`. |
| `source_url` | The page the date and quote were taken from (`https://` only). |
| `publisher` | Who published that page. |
| `quote` | One passage of at most 25 words, copied exactly from that page. |
| `yardsticks_available` | The channel yardsticks that had a daily bar on `first_session`, sorted by plain string order. A missing yardstick means no measurement for that channel, never a proxy. |

## Curation rules

1. **Period.** Events from 1 January 2000 onward, so that the yardsticks' daily history covers them.
2. **One confirmed source per event.** Official sources first: governments, regulators, central banks, international bodies (UN, WHO, OPEC), the Federal Register and company filings with the SEC. When no official page states the date, a major wire, broadcaster, trade journal or encyclopedia page is used. Every URL was fetched during curation and the quote was found on it. An event whose date could not be confirmed this way is left out.
3. **First session.** If the news broke before or during the regular session (09:30 to 16:00 New York time), `first_session` is that day. If it broke after the 16:00 close, at a weekend or on a market holiday, it is the next NYSE session. NYSE holidays include Good Friday, Juneteenth from 2022, and weekend holidays moved to the nearest weekday (a Saturday New Year's Day is not moved). Unscheduled closures count too: 11 to 14 September 2001, 11 June 2004, 2 January 2007, 29 and 30 October 2012, 5 December 2018 and 9 January 2025. So the September 2001 attacks have `first_session` 17 September 2001, the day markets reopened.
4. **Quotes.** Exact text, one passage, no ellipsis or edits, at most 25 words counted by whitespace. A quote may carry policy figures such as a tariff rate, never a price, return or market level.
5. **No market data.** No prices, returns, moves or yields anywhere in the file. The only date is `first_session`.
6. **Yardsticks.** Taken from each symbol's daily trading calendar on yfinance (dates only), which also reflects launch dates: `BDRY` from March 2018, `HYG` from April 2007, `BZ=F` from July 2007, `ITA` from May 2006, `FXI` from October 2004, `EEM` from April 2003, `SOXX` from July 2001. Futures can have single missing days; the list follows the calendar, not the launch date.
7. **Neutral wording.** Names say what happened and who acted, in the plainest terms the source supports.
8. **Several events in one episode** (for example the April 2025 tariffs and their pause, or the June 2025 strikes) are separate rows when each had its own first session.
