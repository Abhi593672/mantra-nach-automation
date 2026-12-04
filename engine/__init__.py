"""Mantra Capital collection automation engine."""
import os as _os
import time as _time

# All dates and times in the portal are India time (IST), whatever time zone the server uses.
_os.environ['TZ'] = 'Asia/Kolkata'
if hasattr(_time, 'tzset'):   # Linux / macOS (Streamlit Cloud, AWS). On Windows the PC's own clock is used.
    _time.tzset()
