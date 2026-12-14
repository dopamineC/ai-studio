"""Module Văn phòng Pixel 2D tự chứa cho AI Software Studio."""

from pixel_office.chatter import (
    format_chatter_line,
    generate_chatter_exchange,
    load_chatter_bank,
    validate_chatter_bank,
)
from pixel_office.live_server import LiveEventServer, get_singleton_live_server
from pixel_office.renderer import (
    THEME_COLORS,
    VALID_EVENT_TYPES,
    VALID_STAGES,
    load_demo_timeline,
    render_office_html,
    validate_timeline,
)

__all__ = [
    "LiveEventServer",
    "get_singleton_live_server",
    "THEME_COLORS",
    "VALID_EVENT_TYPES",
    "VALID_STAGES",
    "load_demo_timeline",
    "render_office_html",
    "validate_timeline",
    "load_chatter_bank",
    "validate_chatter_bank",
    "generate_chatter_exchange",
    "format_chatter_line",
]
