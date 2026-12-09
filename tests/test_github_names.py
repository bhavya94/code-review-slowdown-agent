import pytest

from review_health.github.names import InvalidRepoName, RepoName


@pytest.mark.parametrize(
    ("owner", "name"),
    [("astral-sh", "uv"), ("django", "django"), ("pallets", "flask"), ("python", "cpython"), ("9front", "plan_9.x-1")],
)
def test_real_names_pass(owner: str, name: str) -> None:
    assert str(RepoName(owner, name)) == f"{owner}/{name}"


@pytest.mark.parametrize(
    ("owner", "name"),
    [
        ("-astral", "uv"),  # owner starts with a hyphen
        ("astral_sh", "uv"),  # underscore in an owner
        ("a" * 40, "uv"),  # owner of 40 characters
        ("", "uv"),
        ("astral-sh", ""),
        ("astral-sh", "."),
        ("astral-sh", ".."),
        ("astral-sh", "uv\n"),  # `$` would let this through
        ("astral-sh", "uv/../../user"),
        ("astral-sh", "uv?first=100"),
        ("astral-sh", "x" * 101),
    ],
)
def test_bad_names_fail(owner: str, name: str) -> None:
    with pytest.raises(InvalidRepoName):
        RepoName(owner, name)


def test_names_ignore_case() -> None:
    assert RepoName("Astral-Sh", "UV") == RepoName("astral-sh", "uv")
    assert str(RepoName("PyCQA", "Flake8")) == "pycqa/flake8"
