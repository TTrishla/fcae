"""The FCAE rabbit: a small helper drawn in round glasses at a desk, writing on a clipboard.

Today it sits as a very small icon in a corner of the last story scene and tells clients that a strategic
approval form is agreed together before the final reports are built. It is kept as one reusable piece
(the drawing, its corner card and its CSS) so it can later grow into the site's AI helper with an
"Ask me a question" section: give helper() a button or panel in `extra` and the card stays the same.
"""
from __future__ import annotations

import html

FORM_TITLE = "Strategic approval form"
FORM_CAPTION = "Before we build your final reports, we agree the plan together on this form."


def rabbit_svg(size: int = 64, label: str = "A rabbit in round glasses writing on the strategic approval form") -> str:
    """The rabbit as inline SVG (viewBox 0 0 120 120), drawn at `size` pixels square."""
    return (
        f'<svg class="rabbit" width="{size}" height="{size}" viewBox="0 0 120 120" role="img" '
        f'aria-label="{html.escape(label)}">'
        # ears
        '<ellipse cx="44" cy="22" rx="8" ry="20" fill="#F1F5F9" stroke="#475467" stroke-width="2"/>'
        '<ellipse cx="44" cy="24" rx="3.5" ry="13" fill="#FBCFE8"/>'
        '<ellipse cx="64" cy="20" rx="8" ry="20" fill="#F1F5F9" stroke="#475467" stroke-width="2" '
        'transform="rotate(12 64 20)"/>'
        '<ellipse cx="64" cy="22" rx="3.5" ry="13" fill="#FBCFE8" transform="rotate(12 64 22)"/>'
        # head
        '<circle cx="54" cy="52" r="18" fill="#F8FAFC" stroke="#475467" stroke-width="2"/>'
        # round glasses
        '<circle cx="47" cy="51" r="5.5" fill="#fff" stroke="#1E3A8A" stroke-width="2"/>'
        '<circle cx="61" cy="51" r="5.5" fill="#fff" stroke="#1E3A8A" stroke-width="2"/>'
        '<path d="M52.5 51h3" stroke="#1E3A8A" stroke-width="2"/>'
        '<circle cx="47" cy="52" r="1.6" fill="#0F172A"/><circle cx="61" cy="52" r="1.6" fill="#0F172A"/>'
        # nose and mouth
        '<path d="M52 59l2 2 2-2z" fill="#F472B6"/><path d="M54 61v2m0 0q-2 2-4 1m4-1q2 2 4 1" '
        'stroke="#475467" stroke-width="1.4" fill="none" stroke-linecap="round"/>'
        # body
        '<ellipse cx="54" cy="82" rx="16" ry="14" fill="#F8FAFC" stroke="#475467" stroke-width="2"/>'
        # desk
        '<rect x="12" y="92" width="96" height="7" rx="2" fill="#B45309"/>'
        '<rect x="18" y="99" width="5" height="18" fill="#92400E"/><rect x="97" y="99" width="5" height="18" fill="#92400E"/>'
        # clipboard with the form
        '<g transform="rotate(-8 82 76)">'
        '<rect x="68" y="58" width="28" height="34" rx="3" fill="#FDE68A" stroke="#92400E" stroke-width="1.5"/>'
        '<rect x="76" y="55" width="12" height="6" rx="2" fill="#475467"/>'
        '<rect x="71" y="64" width="22" height="25" fill="#fff"/>'
        '<path d="M73 69h18M73 74h18M73 79h14M73 84h10" stroke="#93C5FD" stroke-width="1.6"/>'
        '</g>'
        # paw holding a pencil
        '<path d="M64 82l18-12" stroke="#1D4ED8" stroke-width="3" stroke-linecap="round"/>'
        '<path d="M82 70l3-2" stroke="#0F172A" stroke-width="3" stroke-linecap="round"/>'
        '<circle cx="66" cy="81" r="4" fill="#F8FAFC" stroke="#475467" stroke-width="1.6"/>'
        '</svg>')


def helper(caption: str = FORM_CAPTION, title: str = FORM_TITLE, extra: str = "", size: int = 56) -> str:
    """The rabbit's corner card: the drawing, the form's name and one plain sentence. `extra` is room for
    what comes later (an "Ask me a question" button or panel); it is empty for now."""
    return (f'<aside class="helper" data-role="helper" aria-label="{html.escape(title)}">'
            f'{rabbit_svg(size)}<div class="helper-text"><b>{html.escape(title)}</b>'
            f'<span>{html.escape(caption)}</span>{extra}</div></aside>')


# Styles for the corner card. Bottom left, so it never covers the Back / Next buttons on the right.
CSS = """
.helper{position:absolute;left:16px;bottom:14px;z-index:5;display:flex;align-items:center;gap:8px;max-width:300px;
 padding:6px 12px 6px 6px;background:rgba(255,255,255,.94);border:1px solid #E3E6EB;border-radius:16px;
 box-shadow:0 4px 12px rgba(15,23,42,.10)}
.helper .rabbit{flex:none}
.helper-text{display:flex;flex-direction:column;gap:2px;font-size:12px;line-height:1.35;color:#475467;text-align:left}
.helper-text b{font-size:12px;color:#1E3A8A}
@media (max-width: 700px){.helper{left:8px;bottom:64px;max-width:220px}.helper .rabbit{width:40px;height:40px}}
"""
