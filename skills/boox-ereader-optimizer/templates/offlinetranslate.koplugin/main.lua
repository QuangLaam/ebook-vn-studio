local Device = require("device")
local NetworkMgr = require("ui/network/manager")
local Translator = require("ui/translator")
local WidgetContainer = require("ui/widget/container/widgetcontainer")

local GOOGLE_TRANSLATE_PKG = "com.google.android.apps.translate"

local function installOfflineFallback()
    if Translator._boox_offline_wrapped then
        return
    end
    local orig_showTranslation = Translator.showTranslation
    if type(orig_showTranslation) ~= "function" then
        return
    end

    Translator._boox_offline_wrapped = true
    Translator.showTranslation = function(self, text, detailed_view, source_lang, target_lang, from_highlight, index)
        if not text or text == "" then
            return
        end
        if not NetworkMgr:isOnline() and Device:isAndroid() then
            local ok, android = pcall(require, "android")
            if ok and android and type(android.dictLookup) == "function" then
                local enabled = true
                if type(android.isPackageEnabled) == "function" then
                    enabled = android.isPackageEnabled(GOOGLE_TRANSLATE_PKG)
                end
                if enabled then
                    if Device:hasClipboard() and Device.input and Device.input.setClipboardText then
                        pcall(Device.input.setClipboardText, text)
                    end
                    android.dictLookup(text, GOOGLE_TRANSLATE_PKG, "text")
                    return
                end
            end
        end
        return orig_showTranslation(self, text, detailed_view, source_lang, target_lang, from_highlight, index)
    end
end

local OfflineTranslate = WidgetContainer:extend{
    name = "offlinetranslate",
    is_doc_only = false,
}

function OfflineTranslate:init()
    installOfflineFallback()
end

installOfflineFallback()

return OfflineTranslate
