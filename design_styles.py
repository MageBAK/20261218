"""Visual direction and caption settings for YouTube category IDs."""
from pathlib import Path

# Thumbnail direction, typography, accent, font, cue size, baseline, transition.
ROWS = {
  1: ("cinematic side profile, soft window light, natural film grain", "#F5F5F0", "Inter", 4, .66, "fade"),
  2: ("night street, dark asphalt, white storefront light, red brake lights, two clashing everyday objects", "#FF2E2E", "Barlow Condensed", 3, .64, "pop"),
 10: ("extreme close-up of a microphone or analog lens, direct flash, 16mm grain", "#FFD447", "IBM Plex Mono", 3, .66, "cut"),
 15: ("low angle, tactile fur and desk objects, warm lamp light, subtle 35mm grain", "#FFB703", "Space Mono", 3, .65, "cut"),
 17: ("stadium floodlights, green turf, red accent, decisive officiating prop", "#FF3B30", "Barlow Condensed", 3, .63, "pop"),
 19: ("evening alley or festival, warm lantern glow, natural architectural framing", "#FFD166", "Plus Jakarta Sans", 4, .66, "fade"),
 20: ("thriller hallway, slightly open doorway, deep shadows, yellow or red light", "#FFE600", "JetBrains Mono", 2, .64, "cut"),
 22: ("candid living room, close-up of party or gift props, 8mm home movie grain", "#FFE875", "Courier Prime", 3, .67, "cut"),
 23: ("deadpan studio still, bold three-color palette, one absurd misplaced prop", "#FFE600", "Anton", 2, .63, "pop"),
 24: ("wide theatrical still, quiet ironic aftermath, clean composition", "#FFD60A", "Oswald", 3, .64, "pop"),
 25: ("editorial flat lay, neutral gray backdrop, civic props such as gavel, folder or microphone", "#D1D5DB", "Inter", 4, .65, "cut"),
 26: ("overhead flat lay, off-white backdrop, tools and finished textures, softbox light", "#2563EB", "Inter", 3, .65, "cut"),
 27: ("tabletop catalog composition, distinct demonstration objects, sharp macro detail", "#93C5FD", "Inter", 4, .65, "cut"),
 28: ("macro circuit board, optical glass or mechanical switch, directional bench light", "#38BDF8", "JetBrains Mono", 3, .65, "cut"),
 29: ("quiet documentary style, muted daylight, uncluttered natural composition", "#F7F5F0", "Source Serif 4", 4, .66, "fade"),
}
HIGHLIGHT = {2, 17, 23, 24}
BOX = {25, 26, 27}
FILM = {10, 15, 20, 22, 28}
PIN_TOP = {25, 26, 27}
ACTION = {2, 17, 23, 24}

def style(category):
    try:
        category = int(category)
    except (ValueError, TypeError):
        category = 24
    if category not in ROWS:
        category = 24
    scene, accent, font, words, y, transition = ROWS[category]
    return {
        "category": category, "scene": scene, "accent": accent, "font": font,
        "words_per_cue": words, "y_ratio": y, "transition": transition,
        "style": ("word_highlight" if category in HIGHLIGHT else
                  "editorial_box" if category in BOX else
                  "film_caption" if category in FILM else "cinematic_minimal"),
        "weight": {1: "Medium", 19: "SemiBold", 20: "Bold", 25: "SemiBold",
                   26: "Medium", 27: "SemiBold", 28: "Medium"}.get(category),
        "uppercase": category in HIGHLIGHT | {10, 20, 22, 28},
        "color": "#111827" if category == 26 else "#F5F5F0",
        "bg": "#18181BDB" if category == 25 else "#1F2937DB" if category == 27
              else "#0A0A0ADB" if category == 20 else "#F8FAFCDB" if category == 26 else None,
        "thumbnail_y": {1: .25, 2: .20, 10: .45, 15: .78, 17: .20, 19: .23,
                        20: .36, 22: .75, 23: .48, 24: .72, 25: .52, 26: .70,
                        27: .72, 28: .50, 29: .75}[category],
        "pin_top": category in PIN_TOP,
        "top_y_ratio": .13 if category in PIN_TOP else .16,
        "top_duration_sec": 30 if category in PIN_TOP else 1.8 if category in ACTION else 2.0,
        "top_fade_sec": 0 if category in PIN_TOP else .35,
    }

def thumbnail_prompt(scene, hook, category):
    cfg = style(category)
    # The exact hook is composited by the renderer, avoiding misspelled model text.
    surface = {
        2: "blank illuminated storefront sign", 10: "blank studio label",
        15: "blank desk nameplate", 17: "blank stadium scoreboard",
        19: "blank festival banner", 20: "blank doorway title panel",
        22: "blank home-video label", 23: "clean studio backdrop with title space",
        25: "blank folder header", 26: "blank printed index card",
        27: "blank specimen card", 28: "blank hardware label",
    }.get(cfg["category"], "clean title space")
    return (f"{scene}, {cfg['scene']}, {surface}, leave a clear area for the short "
            f"hook '{hook}' to be composited later, no visible lettering, full bleed vertical photo")

# Font files are optional. Rendering falls back to DejaVu when unavailable.
FONT_FILES = {
    "Inter": ("ofl/inter/Inter[opsz,wght].ttf", "Bold"),
    "Barlow Condensed": ("ofl/barlowcondensed/BarlowCondensed-ExtraBold.ttf", None),
    "IBM Plex Mono": ("ofl/ibmplexmono/IBMPlexMono-Medium.ttf", None),
    "Space Mono": ("ofl/spacemono/SpaceMono-Bold.ttf", None),
    "Plus Jakarta Sans": ("ofl/plusjakartasans/PlusJakartaSans[wght].ttf", "SemiBold"),
    "JetBrains Mono": ("ofl/jetbrainsmono/JetBrainsMono[wght].ttf", "Bold"),
    "Courier Prime": ("ofl/courierprime/CourierPrime-Bold.ttf", None),
    "Anton": ("ofl/anton/Anton-Regular.ttf", None),
    "Oswald": ("ofl/oswald/Oswald[wght].ttf", "Bold"),
    "Source Serif 4": ("ofl/sourceserif4/SourceSerif4[opsz,wght].ttf", "SemiBold"),
}
