"""Groq-powered, read-only research copilot over the REAL saved NSE scan (see docs/AI_COPILOT.md).

The model proposes tool calls; this package validates and executes them against the pinned, verified generation and returns compact, typed facts. The model never holds a key, a file, a
URL fetcher, a database or a write path, and it cannot change a score. Nothing here runs unless the owner has (1) stored a Groq key locally and (2) recorded an explicit data grant."""
