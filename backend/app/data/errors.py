class StorageError(Exception):
    """A storage failure. The message is safe to show to users: it never contains ARNs, keys or item data."""


class WriteConflict(StorageError):
    """Someone else saved a newer version of the simulation first."""
