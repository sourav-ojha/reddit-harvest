# Human-made Etsy directory: test assets

Plan: ../../docs/TEST-PLAN-human-made-directory.md

- `shops.yaml` (git-ignored, local only: candidates stay private until the owner opts in; template in `shops.example.yaml`), `build.py` static page builder, `TEMPLATES.md` draft messages.
- `uv run --project ../.. python build.py [--preview-candidates]`
- Never publish `docs/preview.html` (it lists unverified candidates); it is git-ignored.
