"""One-folder layout, with read-compatible paths for pre-5.3 flat installs."""
from pathlib import Path

APP = Path(__file__).resolve().parent
PORTABLE = APP.name == 'app' and (APP.parent / 'MAX_LAYOUT.json').is_file()
HOME = APP.parent if PORTABLE else APP
RUNTIME = HOME / 'runtime' if PORTABLE else HOME
MODELS = HOME / 'models' if PORTABLE else HOME
CONFIG = HOME / 'config' if PORTABLE else HOME
DATA = HOME / 'data'
REPORTS = HOME / 'reports'
PROFILES = HOME / 'profiles'
LOGS = HOME / 'logs'
DOWNLOADS = HOME / 'downloads'
BASALT = RUNTIME / 'Basalt'
POLYSTRATA = RUNTIME / 'PolyStrata'
BASALT_MODELS = MODELS / ('Basalt' if PORTABLE else 'BasaltModels')
POLY_MODELS = MODELS / ('PolyStrata' if PORTABLE else 'ModelData')
