from enum import StrEnum

from ripple_contracts.enums import EventSeries, EventWindow


class Window(StrEnum):
    FIRM_REACTION = "firm1"
    FIRM_DRIFT = "firm20"
    SECTOR_REACTION = "theme1"
    SECTOR_DRIFT = "theme20"


WINDOW_SOURCES: dict[Window, tuple[EventSeries, EventWindow]] = {
    Window.FIRM_REACTION: (EventSeries.FIRM, EventWindow.REACTION_1),
    Window.FIRM_DRIFT: (EventSeries.FIRM, EventWindow.DRIFT_2_21),
    Window.SECTOR_REACTION: (EventSeries.THEME, EventWindow.REACTION_1),
    Window.SECTOR_DRIFT: (EventSeries.THEME, EventWindow.DRIFT_2_21),
}
