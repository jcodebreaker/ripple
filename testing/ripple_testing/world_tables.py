from datetime import date

from ripple_contracts.world import (
    HORIZON_SESSIONS,
    Catalogue,
    EventLibrary,
    Horizon,
    WorldTables,
    library_sha256,
)
from ripple_testing.world_fakes import FAKE_AS_OF, fake_catalogue
from ripple_testing.world_fixture import (
    channel_moves,
    channel_priors,
    entity_record,
    fake_sensitivity,
    fixture_panel,
)


def fixture_tables(
    library: EventLibrary, as_of: date = FAKE_AS_OF, catalogue: Catalogue | None = None
) -> WorldTables:
    panel = fixture_panel()
    rows = (catalogue := catalogue or fake_catalogue()).rows
    stop = panel.position(as_of)
    window = HORIZON_SESSIONS[Horizon.H20] - 1
    done = [e for e in library.events if panel.position(e.first_session) + window <= stop]
    closed = library.model_copy(update={"events": done})
    return WorldTables(
        as_of=as_of,
        last_session=as_of,
        catalogue_version=catalogue.catalogue_version,
        library_version=library.library_version,
        library_sha256=library_sha256(library),
        channel_moves=channel_moves(panel, closed),
        channel_priors=channel_priors(panel, as_of),
        sensitivities=[fake_sensitivity(panel, row, as_of) for row in rows],
        records=[entity_record(panel, row, closed) for row in rows],
    )
