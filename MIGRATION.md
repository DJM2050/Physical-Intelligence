# Repository migration record

## Canonical repository

The standalone Physical Intelligence project now lives at:

- https://github.com/DJM2050/Physical-Intelligence

## Source snapshot

This repository was initialized from the following source branch and project directory:

- Source repository: https://github.com/DJM2050/BARI_AI_ML_Agentic_Portfolio_v2.2.0
- Source branch: `feature/physical-intelligence-platform-foundation`
- Source project: `labs/bari-physical-intelligence/`
- Source branch commit at import: `6866f13a3080dfc2b1cc96c3120728feb1a79ae6`

The ROS 2/Nav2 workspace was maintained at the source repository root in `ros2_ws/`; it has been included here at the same relative path so the standalone CI workflow and documented commands resolve consistently.

## Migration method and history

The initial import is a repository snapshot, not a Git history rewrite. The imported source files retain their content and paths relative to the project root, while the standalone repository has its own initial commit history. The original source repository and branch were not deleted or rewritten.

For traceability, use the source commit above when comparing the imported snapshot. Future Physical Intelligence development should use this repository as the canonical location.

## Repository layout

- `src/bari_pi/`: FastAPI service, domain contracts, digital twin, edge adapters, vision and analytics.
- `migrations/`: Alembic schema migrations.
- `tests/`: API, analytics, asset, edge, vision and simulation tests.
- `ros2_ws/`: ROS 2/Nav2 bridge, worker, launch profile and protocol tests.
- `observability/`: Prometheus guidance and Grafana dashboard.
- `deploy/`, `Dockerfile`, `compose.yaml`: deployment assets and reference runtime.
- Root Markdown files: architecture, acceptance, safety, security and operational guides.

## Licensing

No new repository-wide license is asserted by this migration. Review the source project's license declarations and dependencies before redistributing or using the platform commercially.
