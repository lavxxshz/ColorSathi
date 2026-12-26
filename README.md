# Paint App (FastAPI + Jinja2 + HTMX)

## Run
    venv\Scripts\activate          (Windows)   |   source venv/bin/activate   (Mac/Linux)
    uvicorn app.main:app --reload

Open http://127.0.0.1:8000  (pages)  and  http://127.0.0.1:8000/docs  (API docs).

## Test
    pytest

## Layout
- app/core       config, database session, template setup
- app/models     SQLModel tables (Company, Profile, Site)
- app/services   business logic (quotation maths etc), no web code in here
- app/routers/web   HTML pages (Jinja2 + HTMX)
- app/routers/api   JSON API (/api/v1/...) for a future mobile app
- app/ai         colour matching, bill OCR, wall recolour (stubs for later phases)
- app/templates, app/static   pages, PWA manifest, service worker

## Known placeholders (replace in Phase 1)
- No login yet: pages use a single demo company (get_demo_company in routers/web/pages.py).
- Tailwind and HTMX load from a CDN for development. Build Tailwind properly before launch.
- Database tables are created on startup. Switch to Alembic migrations before using PostgreSQL for real data.
