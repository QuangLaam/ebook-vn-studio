-- KOReader Custom Touch Zones for Onyx Boox (single source of truth, paired with boox-ux.preset.json)
-- Center (x: 0.2..0.8, y: 0.2..0.75):   Swipe DOWN -> KOReader Top Menu (TOC, Bookmarks, Settings)
--                                       (well below Boox OS top-left Notification Shade!)
-- Top-right (x: 0.5..1, y: 0..0.2):     Unmapped   -> Boox Control Center (Wi-Fi, Light, E-Ink)
-- Bottom-right (x: 0.5..1, y: 0.75..1): Swipe UP   -> KOReader Bottom Font Size Menu (AA)
-- Center (x: 0.3..0.7, y: 0.25..0.75):  Swipe UP   -> Font Size fallback
-- Left 30% / Right 30% (full height):   Tap        -> Previous / Next Page (pair with activate_menu = "swipe")
return {
    ["DTAP_ZONE_BACKWARD"] = {
        ["h"] = 1,
        ["w"] = 0.3,
        ["x"] = 0,
        ["y"] = 0,
    },
    ["DTAP_ZONE_CONFIG"] = {
        ["h"] = 0.25,
        ["w"] = 0.5,
        ["x"] = 0.5,
        ["y"] = 0.75,
    },
    ["DTAP_ZONE_CONFIG_EXT"] = {
        ["h"] = 0.5,
        ["w"] = 0.4,
        ["x"] = 0.3,
        ["y"] = 0.25,
    },
    ["DTAP_ZONE_FORWARD"] = {
        ["h"] = 1,
        ["w"] = 0.3,
        ["x"] = 0.7,
        ["y"] = 0,
    },
    ["DTAP_ZONE_MENU"] = {
        ["h"] = 0.55,
        ["w"] = 0.6,
        ["x"] = 0.2,
        ["y"] = 0.2,
    },
    ["DTAP_ZONE_MENU_EXT"] = {
        ["h"] = 0.5,
        ["w"] = 0.4,
        ["x"] = 0.3,
        ["y"] = 0.25,
    },
}
