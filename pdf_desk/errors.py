"""Failures the page is told about: a sentence for the user, or the files that would be replaced."""


class UserError(Exception):
    """A failure whose message is shown to the user as it is.

    It says in Japanese what happened, and in a second sentence why or what to do, when that is known.
    """


class Conflict(Exception):
    """Writing would replace files the user has not been asked about."""

    def __init__(self, names: list[str]) -> None:
        super().__init__(", ".join(names))
        self.names = names
