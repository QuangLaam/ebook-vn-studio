-- KOReader Custom Tap Zones for Onyx Boox (avoids bottom-bezel EInkWise gesture conflict)
-- Left 30%: Previous Page | Center 40%: Open Top + Bottom Font Size Menus | Right 30%: Next Page
return {
    ["DTAP_ZONE_BACKWARD"] = {
        ["h"] = 1,
        ["w"] = 0.3,
        ["x"] = 0,
        ["y"] = 0,
    },
    ["DTAP_ZONE_FORWARD"] = {
        ["h"] = 1,
        ["w"] = 0.3,
        ["x"] = 0.7,
        ["y"] = 0,
    },
    ["DTAP_ZONE_MENU"] = {
        ["h"] = 0.85,
        ["w"] = 0.4,
        ["x"] = 0.3,
        ["y"] = 0,
    },
    ["DTAP_ZONE_MENU_EXT"] = {
        ["h"] = 0.15,
        ["w"] = 1,
        ["x"] = 0,
        ["y"] = 0,
    },
}
