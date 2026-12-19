"""
Indian date style for the whole project (and the admin): day / month / year.

Django looks here first for English, so every date that is printed without an
explicit format ({{ trip.start_date }}) and every date typed into a Django form or
the admin uses dd/mm/yyyy. ISO dates (2026-12-31) are still accepted as input, which
is what <input type="date"> and the offline sync send.
"""
DATE_FORMAT = "d/m/Y"
SHORT_DATE_FORMAT = "d/m/Y"
DATETIME_FORMAT = "d/m/Y, h:i A"
SHORT_DATETIME_FORMAT = "d/m/Y, h:i A"
TIME_FORMAT = "h:i A"
YEAR_MONTH_FORMAT = "F Y"
MONTH_DAY_FORMAT = "j F"
FIRST_DAY_OF_WEEK = 1          # Monday

DATE_INPUT_FORMATS = [
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%Y-%m-%d",
]
DATETIME_INPUT_FORMATS = [
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y",
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d",
]
