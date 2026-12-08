# Backend layout

```text
project/
  .gitignore                     local credentials, environments and generated files
  .python-version                Python 3.12 for the repository root
  render.yaml                    Render backend web-service blueprint
  NEUROROUTE_BACKEND_IMPLEMENTATION.md
  backend/
    .env                         ignored local credentials
    .env.example                 commented credential template
    .venv/                       ignored local virtual environment
    .python-version              Python 3.12 for the Render root directory
    pyproject.toml, uv.lock       dependencies and locked resolution
    requirements*.txt            production and development exports
    app/
      main.py, config.py         FastAPI lifespan, routes and environment validation
      api/                       inference, media, KB, analytics, jobs and admin routes
      core/                      planning, graph execution, budgets, learning and telemetry
      providers/                 discovery, thin HTTP adapters and quota state
      tools/                     guarded search, fetch and symbolic tools
      rag/                       ingestion, retrieval and grounding
      eval/                      benchmark scoring and calibration
      db/                        MongoDB connection, indexes and repositories
      jobs/                      resumable job handling
      utils/                     IDs, logging, security and time
    config/defaults.yaml         versioned runtime defaults, seeded to MongoDB
    scripts/                     bootstrap, safe checks and live verification
    tests/unit/                  isolated behavior tests
    tests/integration/           opt-in dedicated Atlas database test
    docs/                        setup, operation, deployment and audit guides
  frontend/
    README.md                    separately reserved frontend project
```

The runtime packages contain working modules. Unused docstring-only files were removed
during Phase 12. `backend/.env` is local and excluded by the root `.gitignore`.
