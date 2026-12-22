"""The application object Uvicorn serves: python -m ifp_common.serve app.main:app

Everything is in app/service.py. Importing this module reads the settings and the key
files; a missing setting or key file stops the process with one plain line.
"""

from app.service import create

app = create()
