class UserError(Exception):
    """A rule was broken. The message is Dutch and shown to the user as is."""


class NameTaken(UserError):
    """Someone already has this name. When joining, that is usually the person themselves."""
