from utils.text_encoding import repair_mojibake


def test_repair_mojibake_restores_spanish_accents_and_emojis():
    broken = "\u00f0\u0178\u0152\u0160\u00e2\u0161\u201c\u00ef\u00b8\u008f Ma\u00c3\u00b1ana ser\u00c3\u00a1"

    assert repair_mojibake(broken) == "🌊⚓️ Mañana será"


def test_repair_mojibake_leaves_valid_text_unchanged():
    text = "🌊⚓️ Mañana será en Constitución"

    assert repair_mojibake(text) == text
