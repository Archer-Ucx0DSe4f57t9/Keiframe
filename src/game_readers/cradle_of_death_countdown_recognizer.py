"""Compatibility imports for the original offline template debugger."""
from importlib import import_module

_legacy = import_module("src.map_handlers.Cradle of Death.legacy_template_recognizer")
CradleCountdownConfig = _legacy.CradleCountdownConfig
CountdownCandidate = _legacy.CountdownCandidate
CradleOfDeathCountdownRecognizer = _legacy.CradleOfDeathCountdownRecognizer

__all__ = ["CradleCountdownConfig", "CradleOfDeathCountdownRecognizer", "CountdownCandidate"]
