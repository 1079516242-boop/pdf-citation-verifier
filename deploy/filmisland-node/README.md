# filmisland-node

Zero-cost 24/7 node for FilmIsland AI, running on **Render Free** (0.1 CPU / 512 MB, no credit card) with a **Cloudflare Worker cron** keep-alive ping (Render free web services spin down after 15 idle minutes).

Pure Python standard library web service:

- `GET /health` — uptime, in-process heartbeat, runtime info, which env keys are configured (booleans only)
- `GET /keepalive` — hit counter called by the cron keep-alive
- `GET /task/cpu?n=300000` — real CPU job (sieve of Eratosthenes) with measured elapsed time
- `GET /task/llm?q=Reply%20OK` — real LLM call via Groq / OpenRouter free tier when `GROQ_API_KEY` / `OPENROUTER_API_KEY` env vars are set (keys are never logged or returned)

No secrets are stored in this repository.
