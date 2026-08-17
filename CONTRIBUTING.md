# Contributing

## Required checks

```bash
PYTHONPATH=app python3 -W error::ResourceWarning -m unittest discover -s tests -v
PYTHONPATH=app python3 -m compileall -q app tests build_backend.py
node --check --input-type=commonjs < <(sed -n '/<script>/,/<\/script>/p' web/index.html | sed '1d;$d')
python3 scripts/build-release.py
python3 -m pip wheel . --no-deps --no-build-isolation -w dist
git diff --check
```

Never add real Codex transcripts, prompts, responses, API keys, internal source paths, or user data
to tests. App Server fixtures must be synthetic and sanitized.

Protocol changes require fixtures and tests for both supported schema dialects. Installation changes
require tests proving unrelated hooks and tracked metadata remain intact.
