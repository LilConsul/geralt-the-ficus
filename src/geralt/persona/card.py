"""Geralt's card: the image for a mood state and its HTML with health styling."""

import base64
import html
from pathlib import Path

from geralt.persona.mood import STATES

ASSETS_DIR = Path(__file__).with_name("assets")
EXTENSIONS = ("png", "jpg", "webp", "svg")
MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml"}


def _image(state: str, directory: Path) -> Path | None:
    for extension in EXTENSIONS:
        candidate = directory / f"{state}.{extension}"
        if candidate.is_file():
            return candidate
    return None


def image_for_state(state: str, directory: Path = ASSETS_DIR) -> Path | None:
    """The state's own image (photos before svg), else the first image of any state."""
    for name in (state, *STATES):
        found = _image(name, Path(directory))
        if found:
            return found
    return None


def card_html(image: Path | None, style: dict, state: str, line: str) -> str:
    """HTML for the card: the styled photo (or a leaf emoji), the state and the line."""
    css = (
        f"transform: scale({style['scale']}) rotate({style['rotate_deg']}deg); "
        f"filter: grayscale({style['grayscale']}); opacity: {style['opacity']}; "
        "transition: all 0.8s ease; max-width: 100%; max-height: 420px; border-radius: 12px;"
    )
    if image is None:
        picture = f'<div style="font-size: 160px; text-align: center; {css}">🌿</div>'
    else:
        mime = MIME[image.suffix.lstrip(".").lower()]
        data = base64.b64encode(image.read_bytes()).decode("ascii")
        picture = f'<img src="data:{mime};base64,{data}" alt="Geralt, {state}" style="{css}">'
    return (
        '<div style="text-align: center;">'
        f'<div style="height: 440px; display: flex; align-items: center; '
        f'justify-content: center;">{picture}</div>'
        f'<div style="font-size: 1.4rem; font-weight: 600; margin-top: 8px;">'
        f"{html.escape(state.capitalize())}</div>"
        f'<div style="font-size: 1.2rem; font-style: italic; margin-top: 4px;">'
        f"“{html.escape(line)}”</div>"
        "</div>"
    )
