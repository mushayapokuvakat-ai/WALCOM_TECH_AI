"""Vertical Packs & Multilingual (including South African languages) definitions for WALCOM."""
from __future__ import annotations

PACKS: dict[str, dict[str, str]] = {
    "general": {
        "title": "General Everyday PC Control",
        "summary": "Balanced voice control for apps, dictation, files, web, and daily productivity.",
        "prompt_addon": "",
    },
    "accessibility": {
        "title": "Accessibility Pack (Blind / Low-Vision / Motor)",
        "summary": "High-contrast large-print HUD, rich spoken window/focus narration, NVDA/Narrator harmony.",
        "prompt_addon": (
            "\nACCESSIBILITY MODE ACTIVE:\n"
            "- Never assume the user can see the screen. Describe outcomes and window context clearly in words.\n"
            "- Proactively use read_active_window or describe_screen when entering a new dialog.\n"
            "- Keep spoken structure linear and concise so it coexists cleanly with screen readers (NVDA/JAWS/Narrator).\n"
        ),
    },
    "elder_care": {
        "title": "Elder-Care & Independent Living Pack",
        "summary": "Simplified Big-Button Senior HUD, Scam & Phishing Guardian, gentle pacing, and Family Care view.",
        "prompt_addon": (
            "\nELDER-CARE MODE ACTIVE:\n"
            "- Speak warmly, patiently, and free of technical jargon.\n"
            "- If the user mentions an urgent prize, bank alert, OTP code, gift card, tax threat, or suspicious link, "
            "proactively run check_for_scam and warn them clearly before taking any action.\n"
        ),
    },
    "business": {
        "title": "Small Business & Freelancer Pack",
        "summary": "Encrypted client CRM, follow-up tracking, instant voice invoice/quote generator, and ROI metrics.",
        "prompt_addon": (
            "\nBUSINESS PRODUCTIVITY MODE ACTIVE:\n"
            "- Use CRM tools (add_client_contact, log_client_note, list_client_followups) to track leads and clients.\n"
            "- Use generate_invoice when asked to prepare a quote or invoice, and get_roi_summary for time-saved stats.\n"
        ),
    },
}

LANGUAGES: list[tuple[str, str]] = [
    ("auto", "Automatic (match whatever language you speak)"),
    ("en", "English"),
    ("zu", "isiZulu (South Africa)"),
    ("xh", "isiXhosa (South Africa)"),
    ("af", "Afrikaans (South Africa)"),
    ("st", "Sesotho (South Africa)"),
    ("tn", "Setswana (South Africa)"),
    ("nso", "Sepedi / Northern Sotho (South Africa)"),
    ("sw", "Kiswahili"),
    ("fr", "Français (French)"),
    ("pt", "Português (Portuguese)"),
    ("es", "Español (Spanish)"),
    ("ar", "العربية (Arabic)"),
]

LANGUAGE_NAMES: dict[str, str] = {code: label for code, label in LANGUAGES}


def language_instruction(code: str) -> str:
    c = (code or "auto").strip().lower()
    if c == "auto" or c not in LANGUAGE_NAMES:
        return "Answer in the exact language the user most recently spoke."
    name = LANGUAGE_NAMES[c]
    return (
        f"Preferred language: {name} ({c}). Understand both {name} and English (including natural "
        f"code-switching), and reply in {name} unless the user explicitly asks for another language."
    )
