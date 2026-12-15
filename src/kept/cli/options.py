"""Reading the command line's options: --name value, repeated ones, whole numbers."""




def option(argv: list[str], name: str) -> str | None:
    for i, arg in enumerate(argv):
        if arg == name and i + 1 < len(argv):
            return argv[i + 1]
    return None


def options(argv: list[str], name: str) -> list[str]:
    """Every value of a repeatable option: --chat a --chat b -> ["a", "b"]."""
    return [argv[i + 1] for i, arg in enumerate(argv) if arg == name and i + 1 < len(argv)]


def int_option(argv: list[str], name: str) -> int | None:
    value = option(argv, name)
    if value is None:
        return None
    if not value.isdigit():
        raise ValueError(f"{name} needs a whole number, got {value!r}")
    return int(value)
