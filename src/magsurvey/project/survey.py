"""The survey details a processing report states (client, acquisition, geometry).

They are stored in the project file under ``survey``; keys not listed here (from
older projects or other tools) are kept and reported as they are."""

from __future__ import annotations

#: key, label, kind ("text" or "number"), hint
SURVEY_FIELDS: tuple[tuple[str, str, str, str], ...] = (
    ("survey_type", "Survey type", "text", "ground, airborne (fixed-wing or helicopter), drone, marine"),
    ("client", "Client", "text", ""),
    ("contractor", "Acquired by", "text", "company or team that flew or walked the survey"),
    ("area", "Area / location", "text", ""),
    ("dates", "Acquisition dates", "text", "e.g. 2026-03-02 to 2026-03-09"),
    ("instrument", "Magnetometer", "text", "e.g. caesium vapour, 10 Hz"),
    ("sensor_height_m", "Sensor height (m)", "number", "above ground (drape) or terrain clearance"),
    ("line_spacing_m", "Line spacing (m)", "number", ""),
    ("tie_line_spacing_m", "Tie-line spacing (m)", "number", ""),
    ("line_direction_deg", "Line direction (°)", "number", "azimuth of the traverse lines, clockwise from north"),
    ("base_station", "Base station", "text", "location and instrument of the diurnal base station"),
)
SURVEY_TYPES = ("ground", "airborne (fixed-wing)", "airborne (helicopter)", "drone (UAV)", "marine")


def survey_rows(survey: dict | None) -> list[tuple[str, str]]:
    """(label, value) for every recorded detail, in the form's order, then any
    other keys; empty values are left out."""
    survey = dict(survey or {})
    rows = []
    for key, lab, _, _ in SURVEY_FIELDS:
        v = survey.pop(key, None)
        if v not in (None, ""):
            rows.append((lab, f"{v:g}" if isinstance(v, float) else str(v)))
    rows += [(k.replace("_", " "), str(v)) for k, v in survey.items() if v not in (None, "")]
    return rows
