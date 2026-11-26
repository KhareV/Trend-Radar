"""P19 optional, governed, read-only research copilot (local synthetic fixtures and a deterministic mock only).

Nothing in this package imports a model SDK or an HTTP client, reads a provider credential or opens a socket. External provider
adapters exist only as unconditionally disabled stubs (``providers.py``); activation is a documented contract that this phase
cannot satisfy (``policy.evaluate_activation``).
"""
