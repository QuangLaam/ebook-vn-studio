-- User patch for KOReader (Boox E-Reader Optimizer):
--   1. Fixes invisible newly-saved highlights when an EPUB has unsorted/out-of-order
--      annotation XPointer positions (replaces early `break` in drawXPointerSavedHighlight).
--   2. Keeps trailing punctuation (.,:;?!…)]"”’) when adjusting the end boundary with
--      buttons 3 (▒☓◁) and 4 (▒▒▷) instead of skipping punctuation on word-boundary steps.
--   3. Long-pressing button 1 (◁▒▒) extends to start of sentence (or previous sentence if already there);
--      long-pressing button 4 (▒▒▷) extends to end of sentence (or next sentence if already there).
--   4. Prevents ConfigDialog from immediately self-closing on the trailing `swipe` event of the
--      very same downward swipe that opened both Top Menu + Bottom AA Menu (show_bottom_menu = true).
--   5. Falls back to global `config_panel_index` (e.g. 4 = AA) when a book has no saved panel index.
local Blitbuffer = require("ffi/blitbuffer")
local ButtonDialog = require("ui/widget/buttondialog")
local ConfigDialog = require("ui/widget/configdialog")
local Event = require("ui/event")
local ReaderConfig = require("apps/reader/modules/readerconfig")
local ReaderHighlight = require("apps/reader/modules/readerhighlight")
local ReaderMenu = require("apps/reader/modules/readermenu")
local ReaderView = require("apps/reader/modules/readerview")
local UIManager = require("ui/uimanager")
local util = require("util")

if not ReaderView._boox_no_early_break_patched then
    ReaderView._boox_no_early_break_patched = true

    function ReaderView:drawXPointerSavedHighlight(bb, x, y)
        local do_cache = self.view_mode == "page"
        local colorful
        local page = self.document:getCurrentPage()
        if self.highlight.page_boxes[page] ~= nil then
            for _, box in ipairs(self.highlight.page_boxes[page]) do
                table.insert(self.highlight.visible_boxes, box)
                self:drawHighlightRect(bb, x, y, box.rect, box.drawer, box.color, box.draw_mark)
                if box.colorful then
                    colorful = true
                end
            end
        else
            if do_cache then
                self.highlight.page_boxes[page] = {}
            end
            local cur_view_top = self.document:getCurrentPos()
            local cur_view_bottom
            if self.view_mode == "page" and self.document:getVisiblePageCount() > 1 then
                cur_view_bottom = cur_view_top + 2 * self.ui.dimen.h
            else
                cur_view_bottom = cur_view_top + self.ui.dimen.h
            end
            for index, item in ipairs(self.ui.annotation.annotations) do
                if item.drawer and item.pos0 and item.pos1 then
                    local start_pos = self.document:getPosFromXPointer(item.pos0)
                    if start_pos <= cur_view_bottom then
                        local end_pos = self.document:getPosFromXPointer(item.pos1)
                        if end_pos >= cur_view_top then
                            local boxes = self.document:getScreenBoxesFromPositions(item.pos0, item.pos1, true)
                            if boxes then
                                local drawer = item.drawer
                                local color = item.color and Blitbuffer.colorFromName(item.color)
                                if not colorful and color and not Blitbuffer.isColor8(color) then
                                    colorful = true
                                end
                                local draw_note_mark = item.note and true or nil
                                for _, box in ipairs(boxes) do
                                    if box.h ~= 0 then
                                        local hl_box = {
                                            index     = index,
                                            rect      = box,
                                            drawer    = drawer,
                                            color     = color,
                                            draw_mark = draw_note_mark,
                                            colorful  = colorful,
                                        }
                                        if do_cache then
                                            table.insert(self.highlight.page_boxes[page], hl_box)
                                        end
                                        table.insert(self.highlight.visible_boxes, hl_box)
                                        self:drawHighlightRect(bb, x, y, box, drawer, color, draw_note_mark)
                                        draw_note_mark = draw_note_mark and false
                                    end
                                end
                            end
                        end
                    end
                end
            end
        end
        return colorful
    end
end

if not ReaderHighlight._boox_keep_punct_patched then
    ReaderHighlight._boox_keep_punct_patched = true
    local orig_updateHighlightRolling = ReaderHighlight.updateHighlightRolling

    local TRAILING_PUNCT = {
        ["."] = true, [","] = true, [":"] = true, [";"] = true,
        ["?"] = true, ["!"] = true, [")"] = true, ["]"] = true,
        ["}"] = true, ['"'] = true, ["'"] = true, ["%"] = true,
        ["\u{2026}"] = true, -- …
        ["\u{201D}"] = true, -- ”
        ["\u{2019}"] = true, -- ’
        ["\u{00BB}"] = true, -- »
        ["\u{203A}"] = true, -- ›
    }

    local function extendOverTrailingPunct(doc, start_xp, base_xp, max_steps)
        local cur = base_xp
        local before_txt = doc:getTextFromXPointers(start_xp, cur) or ""
        local before_len = #before_txt
        for _ = 1, (max_steps or 3) do
            local nxt = doc:getNextVisibleChar(cur)
            if not nxt or doc:compareXPointers(cur, nxt) ~= 1 then
                break
            end
            local after_txt = doc:getTextFromXPointers(start_xp, nxt) or ""
            if #after_txt <= before_len then
                break
            end
            local added = after_txt:sub(before_len + 1)
            if not TRAILING_PUNCT[added] then
                break
            end
            cur = nxt
            before_len = #after_txt
        end
        return cur
    end

    function ReaderHighlight:updateHighlightRolling(highlight, side, direction, move_by_char)
        if move_by_char or side ~= 1
            or not (G_reader_settings and G_reader_settings:nilOrTrue("boox_highlight_keep_punctuation")) then
            return orig_updateHighlightRolling(self, highlight, side, direction, move_by_char)
        end

        local doc = self.ui.document
        local start_xp = highlight.pos0
        local end_xp = highlight.pos1
        if not (doc and start_xp and end_xp) then
            return orig_updateHighlightRolling(self, highlight, side, direction, move_by_char)
        end

        local candidate
        if direction == -1 then
            -- Button 3 (▒☓◁): trim back a word, keeping trailing punctuation if strictly before old end
            local word_end = doc:getPrevVisibleWordEnd(end_xp)
            if not word_end then
                return
            end
            local punct_end = extendOverTrailingPunct(doc, start_xp, word_end, 3)
            if doc:compareXPointers(punct_end, end_xp) == 1 then
                candidate = punct_end
            else
                candidate = word_end
            end
        else
            -- Button 4 (▒▒▷): first include attached trailing punctuation; otherwise step to next word + its punctuation
            local cur_punct_end = extendOverTrailingPunct(doc, start_xp, end_xp, 3)
            if doc:compareXPointers(end_xp, cur_punct_end) == 1 then
                candidate = cur_punct_end
            else
                local word_end = doc:getNextVisibleWordEnd(end_xp)
                if not word_end then
                    return
                end
                candidate = extendOverTrailingPunct(doc, start_xp, word_end, 3)
            end
        end

        local order = doc:compareXPointers(start_xp, candidate)
        if order == nil or order <= 0 then
            return
        end
        highlight.pos1 = candidate
        highlight.text = doc:getTextFromXPointers(start_xp, candidate)
        if not doc:isXPointerInCurrentPage(candidate) then
            if self.view.view_mode == "page" then
                self.ui:handleEvent(Event:new("GotoXPointer", candidate))
            else
                local end_y = doc:getPosFromXPointer(candidate)
                local top_y = end_y - math.floor(self.screen_h * 2/3)
                self.ui.rolling:_gotoPos(top_y)
            end
        end
        return true
    end
end

if not ReaderHighlight._boox_hold_sentence_patched then
    ReaderHighlight._boox_hold_sentence_patched = true
    local orig_showHighlightDialog = ReaderHighlight.showHighlightDialog

    local SENT_END = {
        ["."] = true, ["?"] = true, ["!"] = true,
        ["\u{2026}"] = true, -- …
    }
    local CLOSING_WRAP = {
        ['"'] = true, ["'"] = true, [")"] = true, ["]"] = true, ["}"] = true,
        ["\u{201D}"] = true, -- ”
        ["\u{2019}"] = true, -- ’
        ["\u{00BB}"] = true, -- »
        ["\u{203A}"] = true, -- ›
    }
    local SPACE_CHAR = {
        [" "] = true, ["\t"] = true, ["\u{00A0}"] = true,
    }

    local function isNewline(ch)
        return ch == "\n" or ch == "\r"
    end

    local function isDigit(ch)
        return ch ~= "" and ch:match("^[0-9]$") ~= nil
    end

    local function stepForwardChar(doc, state)
        local nxt = doc:getNextVisibleChar(state.cur)
        if not nxt or doc:compareXPointers(state.cur, nxt) ~= 1 then
            return nil, ""
        end
        local txt = doc:getTextFromXPointers(state.anchor, nxt) or ""
        local ch = txt:sub(#state.prev_txt + 1)
        state.cur = nxt
        state.prev_txt = txt
        if #txt > 64 then
            state.anchor = nxt
            state.prev_txt = doc:getTextFromXPointers(nxt, nxt) or ""
        end
        return nxt, ch
    end

    local function stepBackwardChar(doc, state)
        local prv = doc:getPrevVisibleChar(state.cur)
        if not prv or doc:compareXPointers(prv, state.cur) ~= 1 then
            return nil, ""
        end
        local txt = doc:getTextFromXPointers(prv, state.anchor) or ""
        local added = #txt - #state.prev_txt
        local ch = added > 0 and txt:sub(1, added) or ""
        state.cur = prv
        state.prev_txt = txt
        if #txt > 64 then
            state.anchor = prv
            state.prev_txt = doc:getTextFromXPointers(prv, prv) or ""
        end
        return prv, ch
    end

    local function isAlreadyAtSentenceEnd(hl_text)
        if not hl_text or hl_text == "" then return false end
        local s = hl_text:gsub("%s+$", "")
        local chars = {}
        for ch in s:gmatch("[%z\1-\127\194-\244][\128-\191]*") do
            chars[#chars + 1] = ch
        end
        for i = #chars, math.max(1, #chars - 3), -1 do
            local ch = chars[i]
            if SENT_END[ch] then
                return true
            end
            if not CLOSING_WRAP[ch] then
                return false
            end
        end
        return false
    end

    local function extendToSentenceEnd(doc, start_xp, end_xp, hl_text)
        local already_at_end = isAlreadyAtSentenceEnd(hl_text)
        if not already_at_end then
            -- If only trailing punctuation (? . ! …” ”) is missing right at end_xp, grab it first
            local cur = end_xp
            local before_txt = doc:getTextFromXPointers(start_xp, cur) or ""
            local before_len = #before_txt
            local hit_end = false
            for _ = 1, 4 do
                local nxt = doc:getNextVisibleChar(cur)
                if not nxt or doc:compareXPointers(cur, nxt) ~= 1 then break end
                local after_txt = doc:getTextFromXPointers(start_xp, nxt) or ""
                if #after_txt <= before_len then break end
                local added = after_txt:sub(before_len + 1)
                if SENT_END[added] then
                    hit_end = true
                    cur = nxt
                    before_len = #after_txt
                elseif hit_end and CLOSING_WRAP[added] then
                    cur = nxt
                    before_len = #after_txt
                else
                    break
                end
            end
            if hit_end and doc:compareXPointers(end_xp, cur) == 1 then
                return cur
            end
        end

        local state = {
            cur = end_xp,
            anchor = end_xp,
            prev_txt = doc:getTextFromXPointers(end_xp, end_xp) or "",
        }

        local passed_content = not already_at_end
        local last_good = end_xp
        for _ = 1, 600 do
            local nxt, ch = stepForwardChar(doc, state)
            if not nxt then
                return last_good
            end
            if isNewline(ch) then
                if passed_content then
                    return last_good
                end
                -- If starting right at end of a paragraph, move to next paragraph sentence
            else
                if not SPACE_CHAR[ch] and not CLOSING_WRAP[ch] and not SENT_END[ch] then
                    passed_content = true
                end
                last_good = nxt
                if passed_content and SENT_END[ch] then
                    -- Peek ahead to skip decimal dots (e.g. 3.14) and keep glued terminators/closing quotes
                    local peek_state = { cur = state.cur, anchor = state.anchor, prev_txt = state.prev_txt }
                    local p_nxt, p_ch = stepForwardChar(doc, peek_state)
                    if ch == "." and p_nxt and isDigit(p_ch) then
                        -- Decimal number, keep scanning
                    else
                        local final_xp = nxt
                        for _ = 1, 4 do
                            local q_state = { cur = state.cur, anchor = state.anchor, prev_txt = state.prev_txt }
                            local q_nxt, q_ch = stepForwardChar(doc, q_state)
                            if q_nxt and (SENT_END[q_ch] or CLOSING_WRAP[q_ch]) then
                                state = q_state
                                final_xp = q_nxt
                            else
                                break
                            end
                        end
                        return final_xp
                    end
                end
            end
        end
        return last_good
    end

    local function advancePastPrevTerminator(doc, stop_xp)
        local state = {
            cur = stop_xp,
            anchor = stop_xp,
            prev_txt = doc:getTextFromXPointers(stop_xp, stop_xp) or "",
        }
        -- Move past the terminator itself, any glued closing quotes (?" / ."), and spaces
        local seen_term = false
        for _ = 1, 8 do
            local snap_cur = state.cur
            local nxt, ch = stepForwardChar(doc, state)
            if not nxt then
                return snap_cur
            end
            if SENT_END[ch] and not seen_term then
                seen_term = true
            elseif SENT_END[ch] then
                -- Extra terminator like ... or ?!
            elseif CLOSING_WRAP[ch] and seen_term then
                -- Closing quote glued to previous sentence terminator
            elseif SPACE_CHAR[ch] or isNewline(ch) then
                -- Whitespace after terminator/closing quote
            else
                return nxt
            end
        end
        return state.cur
    end

    local function extendToSentenceStart(doc, start_xp)
        local state = {
            cur = start_xp,
            anchor = start_xp,
            prev_txt = doc:getTextFromXPointers(start_xp, start_xp) or "",
        }
        local seen_content = false
        local last_good = start_xp
        for _ = 1, 600 do
            local prv, ch = stepBackwardChar(doc, state)
            if not prv then
                return last_good
            end
            if isNewline(ch) then
                if seen_content then
                    -- Trim leading spaces after newline
                    local fstate = { cur = prv, anchor = prv, prev_txt = doc:getTextFromXPointers(prv, prv) or "" }
                    for _ = 1, 4 do
                        local f_nxt, f_ch = stepForwardChar(doc, fstate)
                        if f_nxt and not SPACE_CHAR[f_ch] and not isNewline(f_ch) then
                            return f_nxt
                        end
                    end
                    return last_good
                end
            elseif SENT_END[ch] then
                if seen_content then
                    -- Check decimal dot (e.g. 3.14)
                    local b2 = { cur = state.cur, anchor = state.anchor, prev_txt = state.prev_txt }
                    local b_prv, b_ch = stepBackwardChar(doc, b2)
                    local next_ch = doc:getTextFromXPointers(last_good, last_good) or ""
                    if ch == "." and b_prv and isDigit(b_ch) and isDigit(next_ch) then
                        -- Decimal number, keep scanning
                    else
                        local res = advancePastPrevTerminator(doc, prv)
                        if doc:compareXPointers(res, start_xp) == 1 then
                            return res
                        end
                        return last_good
                    end
                end
            else
                if not SPACE_CHAR[ch] and not CLOSING_WRAP[ch] then
                    seen_content = true
                    last_good = prv
                elseif seen_content and not SPACE_CHAR[ch] then
                    last_good = prv
                end
            end
        end
        return last_good
    end

    function ReaderHighlight:booxExtendHighlightToSentence(index, side)
        if not self.ui.rolling then return end
        local highlight = self.ui.annotation.annotations[index]
        if not (highlight and highlight.pos0 and highlight.pos1) then return end
        local doc = self.ui.document
        local highlight_before = util.tableDeepCopy(highlight)
        local changed = false

        if side == 0 then
            local new_start = extendToSentenceStart(doc, highlight.pos0)
            if new_start and doc:compareXPointers(new_start, highlight.pos0) == 1
                and doc:compareXPointers(new_start, highlight.pos1) == 1 then
                highlight.pos0 = new_start
                highlight.page = new_start
                highlight.chapter = self.ui.toc:getTocTitleByPage(new_start)
                highlight.pageno = doc:getPageFromXPointer(new_start)
                changed = true
            end
        else
            local new_end = extendToSentenceEnd(doc, highlight.pos0, highlight.pos1, highlight.text)
            if new_end and doc:compareXPointers(highlight.pos1, new_end) == 1
                and doc:compareXPointers(highlight.pos0, new_end) == 1 then
                highlight.pos1 = new_end
                changed = true
            end
        end

        if changed then
            highlight.text = util.cleanupSelectedText(doc:getTextFromXPointers(highlight.pos0, highlight.pos1))
            self:writePdfAnnotation("delete", highlight_before)
            self:writePdfAnnotation("save", highlight)
            self.ui:handleEvent(Event:new("AnnotationsModified", { highlight, highlight_before }))
            local target = (side == 0) and highlight.pos0 or highlight.pos1
            if not doc:isXPointerInCurrentPage(target) then
                if self.view.view_mode == "page" then
                    self.ui:handleEvent(Event:new("GotoXPointer", target))
                else
                    local y = doc:getPosFromXPointer(target)
                    self.ui.rolling:_gotoPos(y - math.floor(self.screen_h * 2/3))
                end
            end
            UIManager:setDirty(self.dialog, "ui")
        end
    end

    function ReaderHighlight:showHighlightDialog(index)
        if not self.ui.rolling
            or not (G_reader_settings and G_reader_settings:nilOrTrue("boox_highlight_hold_sentence")) then
            return orig_showHighlightDialog(self, index)
        end
        local orig_bd_new = ButtonDialog.new
        ButtonDialog.new = function(cls, opts)
            if type(opts) == "table" and opts.name == "edit_highlight_dialog"
                and opts.buttons and opts.buttons[2] then
                local row = opts.buttons[2]
                if row[1] then
                    row[1].hold_callback = function()
                        self:booxExtendHighlightToSentence(index, 0)
                    end
                end
                if row[4] then
                    row[4].hold_callback = function()
                        self:booxExtendHighlightToSentence(index, 1)
                    end
                end
            end
            return orig_bd_new(cls, opts)
        end
        local ok, err = pcall(orig_showHighlightDialog, self, index)
        ButtonDialog.new = orig_bd_new
        if not ok then
            error(err)
        end
    end
end

if not ReaderMenu._boox_dual_menu_swipe_patched then
    ReaderMenu._boox_dual_menu_swipe_patched = true
    local orig_onSwipeShowMenu = ReaderMenu.onSwipeShowMenu
    local orig_onSwipeCloseMenu = ConfigDialog.onSwipeCloseMenu

    function ReaderMenu:onSwipeShowMenu(ges)
        local ret = orig_onSwipeShowMenu(self, ges)
        if ret and G_reader_settings and G_reader_settings:nilOrTrue("show_bottom_menu")
            and self.ui and self.ui.config and self.ui.config.config_dialog then
            local cd = self.ui.config.config_dialog
            cd._boox_just_opened = true
            UIManager:scheduleIn(0.6, function()
                cd._boox_just_opened = nil
            end)
        end
        return ret
    end

    function ConfigDialog:onSwipeCloseMenu(arg, ges_ev)
        if self._boox_just_opened and ges_ev and ges_ev.direction == "south" then
            return true
        end
        return orig_onSwipeCloseMenu(self, arg, ges_ev)
    end
end

if not ReaderConfig._boox_default_panel_patched then
    ReaderConfig._boox_default_panel_patched = true
    local orig_onReadSettings = ReaderConfig.onReadSettings

    function ReaderConfig:onReadSettings(config)
        orig_onReadSettings(self, config)
        if not config:readSetting("config_panel_index") then
            local global_idx = G_reader_settings and G_reader_settings:readSetting("config_panel_index")
            if type(global_idx) == "number" and self.options then
                self.last_panel_index = math.max(1, math.min(global_idx, #self.options))
            end
        end
    end
end
