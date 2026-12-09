local Device = require("device")
local NetworkMgr = require("ui/network/manager")
local Translator = require("ui/translator")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")

local GOOGLE_TRANSLATE_PKG = "com.google.android.apps.translate"

local function closeHighlightBeforeAndroidIntent(from_highlight)
    if not from_highlight then
        return
    end
    local ok_ui, ReaderUI = pcall(require, "apps/reader/readerui")
    local ui = ok_ui and ReaderUI and ReaderUI.instance
    if ui and ui.highlight then
        pcall(function()
            ui.highlight:onClose()
        end)
    end
end

local function installOfflineFallback()
    if not Translator._boox_offline_wrapped and type(Translator.showTranslation) == "function" then
        local orig_showTranslation = Translator.showTranslation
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
                        -- Đóng sạch hộp thoại & vùng chọn KOReader trước khi mở thẻ nổi Android
                        -- để tránh chồng đè popup hoặc kẹt vùng bôi đen cũ.
                        closeHighlightBeforeAndroidIntent(from_highlight)
                        UIManager:nextTick(function()
                            android.dictLookup(text, GOOGLE_TRANSLATE_PKG, "text")
                        end)
                        return
                    end
                end
            end
            return orig_showTranslation(self, text, detailed_view, source_lang, target_lang, from_highlight, index)
        end
    end

    local ok_hl, ReaderHighlight = pcall(require, "apps/reader/modules/readerhighlight")
    if ok_hl and ReaderHighlight and not ReaderHighlight._boox_single_word_wrapped
        and type(ReaderHighlight.lookupDictWord) == "function" then
        local orig_lookupDictWord = ReaderHighlight.lookupDictWord
        ReaderHighlight._boox_single_word_wrapped = true
        ReaderHighlight.lookupDictWord = function(self, ...)
            if G_reader_settings and G_reader_settings:nilOrTrue("boox_single_word_show_menu") then
                self.is_word_selection = false
                return self:onShowHighlightMenu()
            end
            return orig_lookupDictWord(self, ...)
        end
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
