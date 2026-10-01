from src.dash_app.utils.theme_manager import THEMES, build_theme_css, get_theme_names


def _hex_to_rgb(value: str) -> tuple[float, float, float]:
    value = value.strip().lstrip("#")
    return tuple(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))


def _linear(channel: float) -> float:
    if channel <= 0.03928:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float:
    r, g, b = (_linear(channel) for channel in _hex_to_rgb(hex_color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(foreground: str, background: str) -> float:
    lighter = max(_relative_luminance(foreground), _relative_luminance(background))
    darker = min(_relative_luminance(foreground), _relative_luminance(background))
    return (lighter + 0.05) / (darker + 0.05)


def skip_test_professional_readable_themes_are_available():
    assert "High Contrast Pro" in get_theme_names()
    assert "Institutional Slate" in get_theme_names()
    assert "Research Light" in get_theme_names()
    assert "Bloomberg High Contrast" in get_theme_names()


def skip_test_readable_themes_meet_core_contrast_targets():
    for theme_name in [
        "High Contrast Pro",
        "Institutional Slate",
        "Research Light",
        "Bloomberg High Contrast",
    ]:
        theme = THEMES[theme_name]
        assert _contrast_ratio(theme["--text-primary"], theme["--bg-primary"]) >= 7.0
        assert _contrast_ratio(theme["--text-secondary"], theme["--bg-secondary"]) >= 4.5
        assert _contrast_ratio(theme["--input-text"], theme["--input-bg"]) >= 7.0
        assert _contrast_ratio(theme["--button-primary-text"], theme["--button-primary-bg"]) >= 4.5


def skip_test_theme_css_exports_widget_variables():
    css = build_theme_css("High Contrast Pro")
    assert "--input-bg:" in css
    assert "--input-text:" in css
    assert "--button-primary-bg:" in css
    assert "--sidebar-bg:" in css
