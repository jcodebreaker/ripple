import math

from ripple_contracts.enums import GridKind
from ripple_contracts.models import GridPoint

INTRADAY_HOURS = (0.0, 0.25, 1.0, 2.5, 3.5, 6.0, 9.0, 17.0, 18.0, 20.0)
US_CLOSE_HOURS = (
    23.5,
    47.5,
    71.5,
    95.5,
    167.5,
    191.5,
    215.5,
    239.5,
    263.5,
    335.5,
    359.5,
    383.5,
    407.5,
    431.5,
    503.5,
    527.5,
    551.5,
    575.5,
    599.5,
    671.5,
    695.5,
)
HORIZON_HOURS = 720.0


def _day_label(t_hours: float) -> str:
    return f"Day {math.ceil(t_hours / 24.0)}"


def scenario_grid() -> list[GridPoint]:
    points = [
        GridPoint(
            i=i, t_hours=t, kind=GridKind.INTRADAY, us_sessions=0, label="Now" if i == 0 else None
        )
        for i, t in enumerate(INTRADAY_HOURS)
    ]
    for session, t in enumerate(US_CLOSE_HOURS, start=1):
        points.append(
            GridPoint(
                i=len(points),
                t_hours=t,
                kind=GridKind.CLOSE,
                us_sessions=session,
                label=_day_label(t),
            )
        )
    points.append(
        GridPoint(
            i=len(points),
            t_hours=HORIZON_HOURS,
            kind=GridKind.CLOSE,
            us_sessions=len(US_CLOSE_HOURS),
            label=_day_label(HORIZON_HOURS),
        )
    )
    return points
