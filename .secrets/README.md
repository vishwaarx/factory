# Secrets

Drop your Google Cloud Vertex AI service-account JSON here as `vertex-key.json`.

The app auto-detects the file at startup and configures the Claude Agent SDK
to use Vertex AI via:

- `CLAUDE_CODE_USE_VERTEX=1`
- `GOOGLE_APPLICATION_CREDENTIALS=...path to vertex-key.json...`
- `ANTHROPIC_VERTEX_PROJECT_ID` (read from the JSON's `project_id` field)
- `CLOUD_ML_REGION` (defaults to `us-east5` — override via env or .env)

Everything in this directory except this README and `.gitignore` is gitignored.
