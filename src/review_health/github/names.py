"""The repository name check. A name that fails it never reaches GitHub."""

import re
from dataclasses import dataclass

OWNER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")


class InvalidRepoName(ValueError):
    pass


@dataclass(frozen=True)
class RepoName:
    """A checked `owner/name`, in lower case. Every RepoName that exists has passed the check.

    GitHub names ignore case, so lower case gives one repository one key in the store.
    """

    owner: str
    name: str

    def __post_init__(self) -> None:
        # fullmatch, not `^...$`: `$` also matches before a final newline.
        if not OWNER.fullmatch(self.owner):
            raise InvalidRepoName("The owner must be 1 to 39 letters, digits or hyphens, and not start with a hyphen.")
        if not NAME.fullmatch(self.name) or self.name in (".", ".."):
            raise InvalidRepoName("The name must be 1 to 100 letters, digits, '.', '_' or '-', and not '.' or '..'.")
        object.__setattr__(self, "owner", self.owner.lower())  # a frozen dataclass sets fields this way
        object.__setattr__(self, "name", self.name.lower())

    def __str__(self) -> str:
        return f"{self.owner}/{self.name}"
