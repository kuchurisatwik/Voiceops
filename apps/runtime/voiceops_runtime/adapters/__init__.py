"""Real provider adapters (Sarvam, telephony) behind the streaming Protocols.

These implement the same interfaces as the mocks (ADR-0002) and are selected by
configuration. They make real HTTP calls when an API key is present; without one
they raise ``ProviderNotConfigured`` so misconfiguration fails fast and loud.
"""
