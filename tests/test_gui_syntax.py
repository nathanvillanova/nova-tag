import ast
from pathlib import Path


def test_gui_module_parses_as_valid_python() -> None:
    gui_path = Path(__file__).parents[1] / "src" / "novatag" / "gui.py"
    ast.parse(gui_path.read_text(encoding="utf-8"), filename=str(gui_path))


def test_conversion_quality_defaults_to_aac_and_persists_selection(
    tmp_path, monkeypatch
):
    from novatag import gui

    monkeypatch.setenv("novatag_DATA_DIR", str(tmp_path))
    assert gui._load_conversion_quality() == "aac_400"

    gui._save_conversion_quality("alac")
    assert gui._load_conversion_quality() == "alac"

    gui._save_conversion_quality("aac_400")
    assert gui._load_conversion_quality() == "aac_400"


def test_invalid_conversion_quality_setting_falls_back_to_default(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("novatag_DATA_DIR", str(tmp_path))
    (tmp_path / "conversion-quality.json").write_text(
        '{"conversion_quality": "unsupported"}', encoding="utf-8"
    )

    from novatag import gui

    assert gui._load_conversion_quality() == "aac_400"
