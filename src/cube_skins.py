"""Cube skins: sticker palettes and procedural sticker patterns, unlocked through achievements.

Each skin gives the six sticker colors (by color index, see RubiksCube), a pattern drawn on
every sticker by the cube shader (src/rendering/renderer.py), an accent color the pattern
uses, and the color of the plastic body. The previews on the customization page draw the
same patterns on the CPU (src/rendering/skin_preview.py).
"""

# Pattern ids, shared with the cube shader (uniform skinPattern)
PATTERNS = {
    "solid": 0, "stripes": 1, "checker": 2, "dots": 3, "glyphs": 4, "neon": 5, "psychedelic": 6,
    "marble": 7, "lava": 8, "feathers": 9, "holo": 10, "static": 11, "pixel": 12, "gems": 13,
    "circuit": 14, "cosmos": 15, "topo": 16, "blueprint": 17, "terrazzo": 18, "carbon": 19,
    "bubbles": 20, "filigree": 21, "suits": 22, "confetti": 23, "waves": 24, "stained_glass": 25,
    "spiral": 26, "sunrise": 27, "digits": 28, "zen": 29, "tiger": 30, "lunar": 31, "hyperdrive": 32,
    "ice": 33,
}

DEFAULT_SKIN = "classic"
_DARK_BODY = (0.055, 0.058, 0.07)
_STANDARD = {0: (1.0, 0.95, 0.0), 1: (1.0, 1.0, 1.0), 2: (0.9, 0.1, 0.1),
             3: (1.0, 0.35, 0.0), 4: (0.0, 0.2, 0.9), 5: (0.0, 0.8, 0.2)}


def _skin(skin_id, name, description, pattern="solid", colors=None, accent=(1.0, 1.0, 1.0),
          body=_DARK_BODY, gloss=0.0, unlock=None, animated=False):
    return {"id": skin_id, "name": name, "description": description, "pattern": pattern,
            "pattern_id": PATTERNS[pattern], "colors": colors, "accent": accent, "body": body,
            "gloss": gloss, "unlock": unlock, "animated": animated}


# In the order the customization page shows them (roughly from easiest to hardest to unlock)
SKINS = [
    _skin("classic", "Classic", "The colors you know. Follows the color scheme chosen in Settings."),
    _skin("cotton_candy", "Cotton Candy", "Soft pastels on a white body. Sweet enough to hurt.",
          colors={0: (1.0, 0.92, 0.55), 1: (0.78, 0.68, 1.0), 2: (1.0, 0.6, 0.78),
                  3: (1.0, 0.74, 0.52), 4: (0.58, 0.8, 1.0), 5: (0.6, 0.95, 0.76)},
          body=(0.94, 0.93, 0.96), gloss=0.05, unlock="first_solve"),
    _skin("candy_stripes", "Candy Stripes", "Every sticker wrapped like a sweet.", pattern="stripes",
          colors={0: (1.0, 0.82, 0.08), 1: (0.95, 0.35, 0.7), 2: (0.88, 0.08, 0.14),
                  3: (1.0, 0.5, 0.05), 4: (0.15, 0.42, 0.95), 5: (0.18, 0.78, 0.3)},
          accent=(0.98, 0.97, 0.95), unlock="solve_5"),
    _skin("checkmate", "Checkmate", "A chessboard on every sticker.", pattern="checker",
          colors=_STANDARD, accent=(0.06, 0.06, 0.07), body=(0.82, 0.82, 0.84), unlock="first_medium"),
    _skin("polka_party", "Polka Party", "Retro dots on loud colors.", pattern="dots",
          colors={0: (0.0, 0.62, 0.64), 1: (0.85, 0.1, 0.55), 2: (0.95, 0.3, 0.2),
                  3: (0.92, 0.7, 0.1), 4: (0.12, 0.2, 0.58), 5: (0.48, 0.78, 0.15)},
          accent=(0.98, 0.96, 0.9), unlock="solve_10"),
    _skin("eight_bit", "8-Bit", "Chunky pixels from the arcade age.", pattern="pixel",
          colors={0: (0.99, 0.84, 0.22), 1: (0.97, 0.97, 0.97), 2: (0.86, 0.14, 0.1),
                  3: (0.98, 0.55, 0.1), 4: (0.2, 0.34, 0.95), 5: (0.18, 0.74, 0.2)},
          body=(0.02, 0.02, 0.02), unlock="first_hard"),
    _skin("marble_hall", "Marble Hall", "Six polished stones held in brass.", pattern="marble",
          colors={0: (0.96, 0.95, 0.92), 1: (0.17, 0.17, 0.19), 2: (0.03, 0.36, 0.24),
                  3: (0.88, 0.6, 0.62), 4: (0.15, 0.25, 0.65), 5: (0.74, 0.3, 0.07)},
          accent=(0.55, 0.52, 0.5), body=(0.55, 0.43, 0.2), gloss=0.3, unlock="solve_25"),
    _skin("noir", "Vintage Print", "Cream paper, ink and faded dyes, like a well-worn old poster.",
          colors={0: (0.92, 0.66, 0.14), 1: (0.94, 0.91, 0.82), 2: (0.72, 0.07, 0.11),
                  3: (0.1, 0.1, 0.12), 4: (0.2, 0.4, 0.6), 5: (0.12, 0.47, 0.36)},
          body=(0.36, 0.33, 0.3), gloss=0.1, unlock="solve_50"),
    _skin("neon_nights", "Neon Nights", "Glowing tubes buzzing in the dark.", pattern="neon",
          colors={0: (0.1, 0.95, 1.0), 1: (1.0, 0.15, 0.75), 2: (0.6, 1.0, 0.1),
                  3: (0.6, 0.32, 1.0), 4: (1.0, 0.45, 0.05), 5: (0.95, 0.95, 1.0)},
          body=(0.02, 0.02, 0.03), unlock="speed_under_1min", animated=True),
    _skin("treasure_hoard", "Treasure Hoard", "Cut gems set in solid gold.", pattern="gems",
          colors={0: (1.0, 0.76, 0.18), 1: (0.85, 0.94, 1.0), 2: (0.85, 0.05, 0.2),
                  3: (0.95, 0.42, 0.08), 4: (0.1, 0.25, 0.95), 5: (0.05, 0.75, 0.35)},
          body=(0.72, 0.52, 0.14), gloss=0.35, unlock="limited_time_win", animated=True),
    _skin("hieroglyphs", "Hieroglyphs", "Windswept desert sand. Only the carved symbols, in chipped teal paint, tell the sides apart.",
          pattern="glyphs", colors={i: (0.72, 0.58, 0.37) for i in range(6)}, accent=(0.24, 0.14, 0.07),
          body=(0.55, 0.43, 0.26), unlock="limited_moves_win"),
    _skin("hologram", "Hologram", "Shifts through the rainbow as you turn it.", pattern="holo",
          colors={0: (1.0, 0.95, 0.4), 1: (0.95, 0.95, 1.0), 2: (1.0, 0.35, 0.4),
                  3: (1.0, 0.62, 0.3), 4: (0.35, 0.5, 1.0), 5: (0.35, 0.95, 0.55)},
          body=(0.6, 0.62, 0.66), gloss=0.3, unlock="daily_first", animated=True),
    _skin("magma_core", "Magma Core", "Cooling rock with molten cracks.", pattern="lava",
          colors={0: (1.0, 0.85, 0.2), 1: (1.0, 0.98, 0.9), 2: (1.0, 0.12, 0.04),
                  3: (1.0, 0.48, 0.04), 4: (0.2, 0.5, 1.0), 5: (0.3, 1.0, 0.3)},
          accent=(0.09, 0.07, 0.065), body=(0.05, 0.04, 0.04), unlock="hard_10"),
    _skin("terrazzo", "Terrazzo", "Chips of stone in every color, set in polished concrete.", pattern="terrazzo",
          colors={0: (0.93, 0.74, 0.3), 1: (0.9, 0.89, 0.86), 2: (0.78, 0.28, 0.24),
                  3: (0.92, 0.52, 0.32), 4: (0.27, 0.42, 0.62), 5: (0.36, 0.6, 0.45)},
          body=(0.6, 0.59, 0.57), gloss=0.25, unlock="all_rounder"),
    _skin("mainframe", "Mainframe", "Copper traces on six circuit boards, with signals racing through them.",
          pattern="circuit", colors=_STANDARD, accent=(1.0, 0.8, 0.42), body=(0.03, 0.07, 0.05),
          unlock="solve_100", animated=True),
    _skin("carbon_fiber", "Carbon Fiber", "Woven twill under a clear coat. Each weave catches the light its own way.",
          pattern="carbon", colors={0: (1.0, 0.84, 0.1), 1: (0.95, 0.95, 0.97), 2: (1.0, 0.12, 0.1),
                                    3: (1.0, 0.45, 0.05), 4: (0.12, 0.35, 1.0), 5: (0.1, 0.9, 0.35)},
          body=(0.035, 0.035, 0.04), gloss=0.4, unlock="speed_hard_60s"),
    _skin("blueprint", "Blueprint", "Every sticker a technical drawing, measured to the last move.",
          pattern="blueprint", colors={0: (0.95, 0.8, 0.25), 1: (0.92, 0.93, 0.95), 2: (0.8, 0.2, 0.2),
                                       3: (0.95, 0.5, 0.15), 4: (0.12, 0.3, 0.68), 5: (0.15, 0.6, 0.4)},
          body=(0.08, 0.15, 0.3), unlock="efficient_hard"),
    _skin("deep_space", "Deep Space", "Six nebulas and a sky full of stars. Legends belong up there.",
          pattern="cosmos", colors={0: (1.0, 0.78, 0.3), 1: (0.85, 0.88, 1.0), 2: (1.0, 0.25, 0.4),
                                    3: (1.0, 0.5, 0.2), 4: (0.25, 0.45, 1.0), 5: (0.2, 0.95, 0.7)},
          body=(0.02, 0.02, 0.05), unlock="solve_500", animated=True),
    _skin("daybreak", "Daybreak", "Seven days, seven sunrises. A neon sun rises over a road that never ends.",
          pattern="sunrise", colors={0: (1.0, 0.85, 0.2), 1: (0.95, 0.92, 1.0), 2: (1.0, 0.2, 0.45),
                                     3: (1.0, 0.5, 0.15), 4: (0.2, 0.55, 1.0), 5: (0.25, 1.0, 0.6)},
          body=(0.06, 0.03, 0.09), unlock="daily_streak_7", animated=True),
    _skin("number_cruncher", "Number Cruncher", "Every move counted. Digits pour down every sticker like a ledger come alive.",
          pattern="digits", colors={0: (1.0, 0.85, 0.15), 1: (0.92, 0.95, 1.0), 2: (1.0, 0.2, 0.2),
                                    3: (1.0, 0.52, 0.1), 4: (0.2, 0.55, 1.0), 5: (0.2, 1.0, 0.45)},
          body=(0.03, 0.03, 0.035), unlock="limited_moves_10", animated=True),
    _skin("lunar_cycle", "Lunar Cycle", "Thirty days, one full cycle. A cratered moon on every sticker, each in its own phase.",
          pattern="lunar", colors={0: (1.0, 0.85, 0.4), 1: (0.92, 0.93, 0.98), 2: (0.95, 0.35, 0.32),
                                   3: (1.0, 0.6, 0.3), 4: (0.4, 0.6, 1.0), 5: (0.45, 0.9, 0.6)},
          body=(0.04, 0.05, 0.09), unlock="daily_30", animated=True),
    _skin("hyperdrive", "Hyperdrive", "Solved in the blink of an eye. The stars stretch into streaks as you jump.",
          pattern="hyperdrive", colors={0: (1.0, 0.82, 0.2), 1: (0.85, 0.9, 1.0), 2: (1.0, 0.2, 0.35),
                                        3: (1.0, 0.5, 0.15), 4: (0.15, 0.4, 1.0), 5: (0.15, 0.9, 0.55)},
          body=(0.03, 0.03, 0.06), unlock="speed_easy_10s", animated=True),
    # Multiplayer
    _skin("champagne", "Champagne", "Pop the cork. Bubbles rise through every sticker.", pattern="bubbles",
          colors={0: (1.0, 0.82, 0.3), 1: (0.98, 0.95, 0.86), 2: (0.92, 0.3, 0.42),
                  3: (1.0, 0.56, 0.25), 4: (0.25, 0.45, 0.85), 5: (0.32, 0.72, 0.4)},
          body=(0.66, 0.53, 0.28), gloss=0.35, unlock="mp_first_win", animated=True),
    _skin("on_air", "On Air", "Your signal, broadcast to the whole lobby.", pattern="waves",
          colors={0: (1.0, 0.88, 0.1), 1: (0.95, 0.97, 1.0), 2: (1.0, 0.15, 0.25),
                  3: (1.0, 0.5, 0.05), 4: (0.15, 0.5, 1.0), 5: (0.2, 1.0, 0.45)},
          body=(0.03, 0.03, 0.04), unlock="mp_host_10", animated=True),
    _skin("apex_predator", "Apex Predator", "Ten rivals down. Wear the stripes of the hunter.", pattern="tiger",
          colors={0: (1.0, 0.78, 0.2), 1: (0.95, 0.93, 0.88), 2: (0.85, 0.2, 0.12),
                  3: (1.0, 0.5, 0.08), 4: (0.25, 0.45, 0.85), 5: (0.3, 0.7, 0.3)},
          accent=(0.06, 0.04, 0.03), body=(0.04, 0.03, 0.03), gloss=0.05, unlock="mp_wins_10"),
    _skin("sleight_of_hand", "Sleight of Hand", "A card trick on every face. Pick a sticker, any sticker.",
          pattern="suits", colors={0: (0.98, 0.78, 0.15), 1: (0.95, 0.93, 0.88), 2: (0.78, 0.08, 0.12),
                                   3: (0.95, 0.45, 0.1), 4: (0.1, 0.22, 0.6), 5: (0.05, 0.45, 0.25)},
          body=(0.05, 0.04, 0.05), gloss=0.1, unlock="mp_hat_trick"),
    _skin("confetti", "Confetti", "A full house deserves a party. Flecks of paper spin on every sticker.",
          pattern="confetti", colors={0: (1.0, 0.86, 0.3), 1: (0.97, 0.97, 0.97), 2: (0.95, 0.25, 0.3),
                                      3: (1.0, 0.58, 0.2), 4: (0.25, 0.5, 0.95), 5: (0.3, 0.82, 0.45)},
          body=(0.92, 0.92, 0.94), gloss=0.1, unlock="mp_full_house", animated=True),
    _skin("crown_jewels", "Crown Jewels", "Royal velvet, gold filigree and a jewel on every sticker. For champions only.",
          pattern="filigree", colors={0: (0.95, 0.68, 0.1), 1: (0.93, 0.91, 0.86), 2: (0.72, 0.04, 0.14),
                                      3: (0.9, 0.38, 0.06), 4: (0.07, 0.18, 0.72), 5: (0.02, 0.52, 0.28)},
          accent=(1.0, 0.8, 0.36), body=(0.72, 0.54, 0.18), gloss=0.4, unlock="mp_wins_25", animated=True),
    _skin("bad_signal", "Bad Signal", "Your cube lost reception.", pattern="static",
          colors=_STANDARD, body=(0.08, 0.08, 0.08), unlock="undo_addict", animated=True),
    _skin("fever_dream", "Fever Dream", "Soft swirls of light drifting slowly over dreamy colors.", pattern="psychedelic",
          colors={0: (1.0, 0.84, 0.3), 1: (0.97, 0.95, 1.0), 2: (0.93, 0.25, 0.32),
                  3: (1.0, 0.55, 0.25), 4: (0.3, 0.45, 0.95), 5: (0.25, 0.8, 0.5)},
          body=(0.16, 0.1, 0.26), gloss=0.1, unlock="secret_scrambler", animated=True),
    _skin("plumage", "Plumage", "Layered feathers in the muted colors of a nocturnal bird.", pattern="feathers",
          colors={0: (0.88, 0.64, 0.28), 1: (0.93, 0.88, 0.76), 2: (0.68, 0.25, 0.15),
                  3: (0.82, 0.46, 0.18), 4: (0.3, 0.42, 0.58), 5: (0.38, 0.52, 0.28)},
          accent=(0.2, 0.12, 0.07), body=(0.2, 0.14, 0.1), gloss=0.05, unlock="night_owl"),
    _skin("topographic", "Topographic", "Contour lines of six imaginary lands. Every tourist needs a map.",
          pattern="topo", colors={0: (0.93, 0.8, 0.45), 1: (0.95, 0.93, 0.87), 2: (0.85, 0.4, 0.35),
                                  3: (0.93, 0.6, 0.35), 4: (0.45, 0.62, 0.8), 5: (0.5, 0.72, 0.45)},
          accent=(0.32, 0.2, 0.1), body=(0.36, 0.3, 0.22), unlock="tourist"),
    _skin("cathedral", "Cathedral", "Stained glass in lead, lit from within. Fit for whoever takes the throne.",
          pattern="stained_glass", colors={0: (1.0, 0.72, 0.1), 1: (0.9, 0.93, 1.0), 2: (0.88, 0.07, 0.12),
                                           3: (1.0, 0.42, 0.06), 4: (0.08, 0.25, 0.92), 5: (0.08, 0.68, 0.25)},
          accent=(0.16, 0.16, 0.17), body=(0.08, 0.08, 0.09), gloss=0.2, unlock="mp_heir"),
    _skin("slow_and_steady", "Slow and Steady", "A snail shell on every sticker. It gets there in the end.",
          pattern="spiral", colors={0: (0.88, 0.7, 0.3), 1: (0.94, 0.89, 0.79), 2: (0.72, 0.22, 0.15),
                                    3: (0.88, 0.5, 0.2), 4: (0.3, 0.43, 0.58), 5: (0.42, 0.57, 0.3)},
          accent=(0.22, 0.13, 0.07), body=(0.3, 0.22, 0.15), gloss=0.15, unlock="mp_lag_warrior"),
    _skin("zen_garden", "Zen Garden", "Raked sand flowing around polished stones. Nothing wasted, not even a move.",
          pattern="zen", colors={0: (0.93, 0.83, 0.5), 1: (0.94, 0.92, 0.88), 2: (0.78, 0.3, 0.25),
                                 3: (0.9, 0.55, 0.28), 4: (0.38, 0.52, 0.7), 5: (0.48, 0.62, 0.4)},
          accent=(0.55, 0.53, 0.5), body=(0.18, 0.13, 0.1), unlock="perfectionist"),
    _skin("ice_cold", "Ice Cold", "Colors frozen under cracked ice. Nerves to match, down to the last second.",
          pattern="ice", colors={0: (0.95, 0.85, 0.35), 1: (0.92, 0.96, 1.0), 2: (0.85, 0.2, 0.3),
                                 3: (0.95, 0.55, 0.25), 4: (0.2, 0.45, 0.95), 5: (0.2, 0.75, 0.55)},
          body=(0.72, 0.82, 0.9), gloss=0.4, unlock="last_second", animated=True),
]
SKINS_BY_ID = {skin["id"]: skin for skin in SKINS}


def get_skin(skin_id):
    return SKINS_BY_ID.get(skin_id, SKINS_BY_ID[DEFAULT_SKIN])


def is_unlocked(skin, achievements_manager):
    achievement = skin.get("unlock")
    if not achievement:
        return True
    return bool(achievements_manager and achievements_manager.is_unlocked(achievement))


def unlocked_count(achievements_manager):
    return sum(1 for skin in SKINS if is_unlocked(skin, achievements_manager)), len(SKINS)


def skins_unlocked_by(achievement_id):
    return [skin for skin in SKINS if skin.get("unlock") == achievement_id]
