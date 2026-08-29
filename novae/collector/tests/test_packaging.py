from pathlib import Path
import tomllib


def test_windows_runtime_declares_timezone_database_dependency() -> None:
    pyproject_path = Path(__file__).parents[1] / "pyproject.toml"
    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    dependencies = pyproject["project"]["dependencies"]

    assert any(
        dependency.startswith("tzdata")
        and "platform_system" in dependency
        and "Windows" in dependency
        for dependency in dependencies
    )
