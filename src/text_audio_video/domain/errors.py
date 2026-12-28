"""Additive user-facing error metadata.

UserFacingError is a plain ValueError subclass: every existing `except ValueError`,
`isinstance(..., ValueError)` membership check (including scheduler._USER_FACING_ERRORS),
and any test asserting exact `str(error)` text keeps working completely unchanged. `code`
(and optional structured `params`) are purely additive attributes the WPF frontend may use
to render a fully localized message instead of the raw engine-language `detail` text --
absent for every exception that wasn't deliberately opted into this classification.
"""
from __future__ import annotations


class UserFacingError(ValueError):
    def __init__(self, message: str, code: str, **params):
        super().__init__(message)
        self.code = code
        self.params = params
