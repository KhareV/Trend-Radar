# Backend Python 3.12 verification environment

The local verification environment is `backend/.venv312`, CPython **3.12.14** on macOS 27.0.1 arm64. It is ignored by Git and must not be committed. The application dependency contract remains `backend/requirements.txt`. [Verified direct-version constraints](../backend/constraints-py312-verified.txt) record the versions used for the 30 October 2026 P01/P02 compatibility run; they are optional for a repeat setup on a compatible Python 3.12 platform. Transitive dependencies are checked with `pip check`, but this file is not a cross-platform lock or a guarantee of future provider behavior.

From the repository root, using an existing Python 3.12 installation:

```sh
python3.12 -m venv backend/.venv312
backend/.venv312/bin/python -m pip install -r backend/requirements.txt -c backend/constraints-py312-verified.txt 'pytest==9.2.0'
backend/.venv312/bin/python -m pip check
cd backend
AUTO_SCAN_ON_STARTUP=false DISABLE_SCHEDULER=1 PYTHONDONTWRITEBYTECODE=1 .venv312/bin/python -m pytest tests -q -p no:cacheprovider
```

Use only disposable SQLite fixtures for API and migration checks. The tests in `tests/test_full_app_contract.py`, `tests/test_identity_and_rights.py` and `tests/test_market_p02.py` create temporary databases or synthetic in-memory records. Do not invoke `POST /api/scan`, activate real providers, or use a production database when reproducing this verification.

Verified direct versions: FastAPI 0.162.0, Pydantic 2.14.2, pydantic-settings 2.16.2, NumPy 2.5.4, pandas 3.1.0, SciPy 1.18.1, SQLAlchemy 2.1.6, yfinance 1.7.0, uvicorn 0.54.0, APScheduler 3.11.3, httpx 0.28.1, python-multipart 0.0.32, python-dateutil 3.0.0 and pytest 9.2.0. Installed uv is 0.13.6; it is not an application dependency. All 13 declared requirements satisfied their specifiers, and `pip check` reported no broken requirements. Exact commands and test results are in the P01/P02 reports.
