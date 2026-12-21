import re
import json
import copy
import unicodedata
from typing import Any

from lxml import etree  # type: ignore

from calibre import prepare_string_for_xml as xml_escape  # type: ignore

from .utils import (
    log, ns, uid, trim, sorted_mixed_keys, open_file, css_to_xpath,
    create_xpath)
from .config import get_config


def get_string(element, remove_ns=False):
    element.text = element.text or ''  # prevent auto-closing empty elements
    markup = trim(etree.tostring(
        element, encoding='utf-8', with_tail=False).decode('utf-8'))
    return re.sub(r'\sxmlns="[^"]+"', '', markup) if remove_ns else markup


def get_name(element):
    if not isinstance(getattr(element, 'tag', None), str):
        return ''
    return etree.QName(element).localname


class Element:
    def __init__(self, element, page_id=None, ignored=False):
        self.element = element
        self.page_id = page_id
        self.ignored = ignored

        self.placeholder: tuple = ()
        self.reserve_elements = []
        self.original = []
        self.column_gap = None

        self.position = None
        self.target_direction = None
        self.translation_lang = None
        self.original_color = None
        self.translation_color = None

        self.remove_pattern = None
        self.reserve_pattern = None
        self.extra_preserved_ids: list[str] = []
        self.merged_reserve_groups: list[list[str]] = []

    def remove_merged_original(self):
        return None

    def _element_copy(self):
        return copy.deepcopy(self.element)

    def set_ignored(self, ignored):
        self.ignored = ignored

    def set_placeholder(self, placeholder):
        self.placeholder = placeholder

    def set_column_gap(self, values):
        self.column_gap = values

    def set_position(self, position):
        self.position = position

    def set_target_direction(self, direction):
        self.target_direction = direction

    def set_translation_lang(self, lang):
        self.translation_lang = lang

    def set_original_color(self, color):
        self.original_color = color

    def set_translation_color(self, color):
        self.translation_color = color

    def set_remove_pattern(self, pattern):
        self.remove_pattern = pattern

    def set_reserve_pattern(self, pattern):
        self.reserve_pattern = pattern

    def get_name(self) -> str | None:
        return None

    def get_attributes(self) -> str | None:
        return None

    def delete(self):
        return None

    def get_raw(self):
        raise NotImplementedError()

    def get_text(self):
        raise NotImplementedError()

    def get_content(self):
        raise NotImplementedError()

    def add_translation(self, translation=None):
        raise NotImplementedError()

    def get_translation(self) -> str | None:
        return None


class SrtElement(Element):
    def get_raw(self):
        return self.element[2]

    def get_text(self):
        return self.get_raw()

    def get_content(self):
        return self.get_text()

    def add_translation(self, translation=None):
        if translation is not None:
            if self.position == 'only':
                self.element[2] = translation
            elif self.position in ('below', 'right'):
                self.element[2] += '\n%s' % translation
            else:
                self.element[2] = '%s\n%s' % (translation, self.element[2])

    def get_translation(self):
        return '\n'.join(self.element)


class PgnElement(Element):
    def get_raw(self):
        return self.element[0]

    def get_text(self):
        return self.get_raw().strip('{}')

    def get_content(self):
        return self.get_text()

    def add_translation(self, translation=None):
        if translation is not None:
            if self.position == 'only':
                self.element[1] = translation
            else:
                content = (self.get_content(), translation)
                if self.position not in ('below', 'right'):
                    content = tuple(reversed(content))
                self.element[1] = ' | '.join(content)

    def get_translation(self):
        if self.element[1] is None:
            return self.element[0]
        return '{%s}' % self.element[1]


class MetadataElement(Element):
    def get_raw(self):
        return self.element.content

    def get_text(self):
        return self.element.content

    def get_content(self):
        return self.element.content

    def add_translation(self, translation=None):
        if translation is not None and translation != self.get_content() \
                and not self.ignored:
            if self.position == 'only':
                self.element.content = translation
            elif self.position in ['above', 'left']:
                self.element.content = '%s %s' % (
                    translation, self.element.content)
            else:
                self.element.content = '%s %s' % (
                    self.element.content, translation)


class TocElement(Element):
    def get_raw(self):
        return self.element.title

    def get_text(self):
        return self.element.title

    def get_content(self):
        return self.element.title

    def add_translation(self, translation=None):
        if translation is not None:
            items = [self.element.title, translation]
            self.element.title = items[-1] if self.position == 'only' else \
                ' '.join(reversed(items) if self.position in ('above', 'left')
                         else items)


_VN_CHAR = (
    r'a-zA-ZăâđêôơưĂÂĐÊÔƠƯ'
    r'áàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩị'
    r'óòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ'
    r'ÁÀẢÃẠẤẦẨẪẬẮẰẲẴẶÉÈẺẼẸẾỀỂỄỆÍÌỈĨỊ'
    r'ÓÒỎÕỌỐỒỔỖỘỚỜỞỠỢÚÙỦŨỤỨỪỬỮỰÝỲỶỸỴ'
)
_TONE_NEW_RE = re.compile(rf'(?<![{_VN_CHAR}])[{_VN_CHAR}]*[oO][àáảãạèéẻẽẹÀÁẢÃẠÈÉẺẼẸ](?![{_VN_CHAR}])')
_TONE_NEW_UY_RE = re.compile(rf'(?<![{_VN_CHAR}])[{_VN_CHAR}]*(?<![qQ])[uU][ỳýỷỹỵỲÝỶỸỴ](?![{_VN_CHAR}])')
_NEW_TO_OLD_PAIRS = {
    'oà': 'òa', 'oá': 'óa', 'oả': 'ỏa', 'oã': 'õa', 'oạ': 'ọa',
    'Oà': 'Òa', 'Oá': 'Óa', 'Oả': 'Ỏa', 'Oã': 'Õa', 'Oạ': 'Ọa',
    'OÀ': 'ÒA', 'OÁ': 'ÓA', 'OẢ': 'ỎA', 'OÃ': 'ÕA', 'OẠ': 'ỌA',
    'oè': 'òe', 'oé': 'óe', 'oẻ': 'ỏe', 'oẽ': 'õe', 'oẹ': 'ọe',
    'Oè': 'Òe', 'Oé': 'Óe', 'Oẻ': 'Ỏe', 'Oẽ': 'Õe', 'Oẹ': 'Ọe',
    'OÈ': 'ÒE', 'OÉ': 'ÓE', 'OẺ': 'ỎE', 'OẼ': 'ÕE', 'OẸ': 'ỌE',
    'uỳ': 'ùy', 'uý': 'úy', 'uỷ': 'ủy', 'uỹ': 'ũy', 'uỵ': 'ụy',
    'Uỳ': 'Ùy', 'Uý': 'Úy', 'Uỷ': 'Ủy', 'Uỹ': 'Ũy', 'Uỵ': 'Ụy',
    'UỲ': 'ÙY', 'UÝ': 'ÚY', 'UỶ': 'ỦY', 'UỸ': 'ŨY', 'UỴ': 'ỤY',
}
_INVARIANT_QUY_MAP = {
    'qùy': 'quỳ', 'qúy': 'quý', 'qủy': 'quỷ', 'qũy': 'quỹ', 'qụy': 'quỵ',
    'Qùy': 'Quỳ', 'Qúy': 'Quý', 'Qủy': 'Quỷ', 'Qũy': 'Quỹ', 'Qụy': 'Quỵ',
    'QÙY': 'QUỲ', 'QÚY': 'QUÝ', 'QỦY': 'QUỶ', 'QŨY': 'QUỸ', 'QỤY': 'QUỴ',
}
_INVARIANT_QUY_RE = re.compile(rf"(?<![{_VN_CHAR}])({'|'.join(_INVARIANT_QUY_MAP)})(?![{_VN_CHAR}])")
_FOREIGN_WORD_GUARD_RE = re.compile(
    r'[fjwzFJWZ]|^(?:chl|br|cl|dr|fl|fr|gl|gr|pl|pr|sc|sk|sl|sm|sn|sp|st|sw)',
    re.IGNORECASE,
)


def _normalize_vi_tones_old(text: str) -> str:
    """Normalize Vietnamese oa/oe/uy to traditional style ('old') and repair qu+y tone placement."""
    text = _INVARIANT_QUY_RE.sub(lambda m: _INVARIANT_QUY_MAP.get(m.group(1), m.group(1)), text)

    def _repl(match) -> str:
        word = match.group(0)
        if _FOREIGN_WORD_GUARD_RE.search(word):
            return word
        for src, dst in _NEW_TO_OLD_PAIRS.items():
            if word.endswith(src):
                return word[:-len(src)] + dst
        return word

    text = _TONE_NEW_RE.sub(_repl, text)
    return _TONE_NEW_UY_RE.sub(_repl, text)


def _polish_vi_inline_markup(markup: str) -> str:
    """Normalize text nodes inside inline XML markup to NFC, traditional tones, and punctuation."""
    tokens = re.split(r'(<[^>]+>)', markup)
    for idx in range(0, len(tokens), 2):
        tok = tokens[idx]
        if not tok:
            continue
        tok = unicodedata.normalize('NFC', tok)
        tok = _normalize_vi_tones_old(tok)
        tok = re.sub(r'(?<=[\wÀ-ỹ”\)])[ \t]+([,;?!])', r'\1', tok)
        tok = re.sub(r'([.?!…])[ \t]{2,}', r'\1 ', tok)
        tok = re.sub(
            r'(?<![-/])\b((?:1[89]|20)\d{2})-((?:1[89]|20)\d{2})\b(?![-/])',
            '\\1\u2013\\2',
            tok,
        )
        tokens[idx] = tok
    return ''.join(tokens)


class PageElement(Element):
    def get_name(self):
        return get_name(self.element)

    def get_raw(self):
        return get_string(self.element, True)

    def get_text(self):
        return trim(''.join(self.element.itertext()))

    def get_attributes(self):
        attributes = dict(self.element.attrib.items())
        return json.dumps(attributes) if attributes else None

    def remove_merged_original(self):
        if self.element.getparent() is not None:
            self._safe_remove(self.element)

    def _safe_remove(self, element, replacement=''):
        previous, parent = element.getprevious(), element.getparent()
        if parent is None:
            return
        if previous is not None:
            previous.tail = (previous.tail or '') + replacement
            previous.tail += (element.tail or '')
        else:
            parent.text = (parent.text or '') + replacement
            parent.text += (element.tail or '')
        element.tail = None
        parent.remove(element)

    def get_content(self):
        element_copy = self._element_copy()
        if self.remove_pattern is not None:
            for noise in element_copy.xpath(
                    self.remove_pattern, namespaces=ns):
                self._safe_remove(noise)
        elements = []
        if self.reserve_pattern is not None:
            elements = element_copy.xpath(self.reserve_pattern, namespaces=ns)
        for eid, element in enumerate(elements):
            replacement = self.placeholder[0].format(format(eid, '05'))
            if get_name(element) in ('sub', 'sup'):
                parent = element.getparent()
                if parent is not None and get_name(parent) == 'a' and \
                        parent.text is None and element.tail is None and \
                        len(parent.getchildren()) == 1:
                    elements[eid] = element = parent
            self.reserve_elements.append(get_string(element, True))
            self._safe_remove(element, replacement)
        return trim(''.join(element_copy.itertext()))

    def _polish_translation(self, translation):
        translation = translation.replace('\n', '<br/>')
        # Convert any stray unreplaced merge/reserve placeholders into line breaks.
        translation = re.sub(r'(\{\{\s*)+id\s*_\s*\d+(\s*\}\})+', '<br/>', translation)
        # Heal single-letter drop-cap <br/> splits at paragraph start.
        translation = re.sub(r'^([A-ZÀ-ỸĐ])<br/>([a-zà-ỹđ])', r'\1\2', translation)
        # Condense consecutive letters (excluding digits) to a maximum of four.
        translation = re.sub(r'(([^\W\d_])\2{3})\2*', r'\1', translation)
        return _polish_vi_inline_markup(translation)

    def _create_new_element(
            self, name, content='', copy_attrs=True, excluding_attrs=[]):
        # Copy the namespaces from the original namespaces to the new ones.
        namespaces = ' '.join(
            'xmlns%s="%s"' % ('' if name is None else ':' + name, value)
            for name, value in self.element.nsmap.items())
        inner_content = trim(content)
        if name != 'a' and inner_content:
            a_children = [
                c for c in self.element
                if isinstance(c.tag, str) and get_name(c) == 'a' and c.get('href')]
            other_children = [
                c for c in self.element
                if isinstance(c.tag, str) and get_name(c) != 'a' and (
                    ''.join(c.itertext()).strip() != '' or
                    (c.tail and c.tail.strip()))]
            if len(a_children) == 1 and not other_children and \
                    not (self.element.text and self.element.text.strip()) and \
                    not (a_children[0].tail and a_children[0].tail.strip()):
                href_val = xml_escape(a_children[0].get('href'))
                inner_content = '<a href="%s">%s</a>' % (
                    href_val, inner_content)
        new_element = etree.XML('<{0} {1}>{2}</{0}>'.format(
            name, namespaces, inner_content))
        # Preserve all attributes from the original element.
        if copy_attrs:
            for name, value in self.element.items():
                if (name == 'id' and self.position != 'only') or \
                        name in excluding_attrs or \
                        (name == 'style' and self.original_color is not None and
                         value == 'color:%s' % self.original_color):
                    continue
                new_element.set(name, value)
        # Set the attributes for the new element.
        new_element.set('dir', self.target_direction or 'auto')
        if self.translation_lang is not None:
            new_element.set('lang', self.translation_lang)
        if self.translation_color is not None:
            new_element.set('style', 'color:%s' % self.translation_color)
        return new_element

    def add_translation(self, translation=None):
        # self.element.tail = None  # Make sure the element has no tail
        if self.original_color is not None:
            for element in self.element.iter():
                if element.text is not None or len(list(element)) > 0:
                    # Some users encountered errors when trying to set the
                    # style on certain child elements, e.g., comment nodes,
                    # so we simply skip those elements. Checking the type may
                    # be a better approach, e.g., isinstance(element.tag, str),
                    # since comment and processing instruction nodes do not
                    # have string tags, e.g., etree.Comment and etree.PI.
                    try:
                        element.set('style', 'color:%s' % self.original_color)
                    except TypeError:
                        log.warn(
                            'Failed to set style on element:',
                            get_string(element))
        if translation is None:
            if self.position in ('left', 'right'):
                self.element.addnext(self._create_table())
                self._safe_remove(self.element)
            return

        # Escape the markups (<m id=1 />) to replace escaped markups.
        translation = xml_escape(translation)
        reserve_groups = self.merged_reserve_groups or [self.reserve_elements]
        use_single_sub = bool(self.merged_reserve_groups)
        for grp in reserve_groups:
            for rid, element in enumerate(grp):
                pattern = self.placeholder[1].format(
                    r'\s*'.join(format(rid, '05')))
                # Prevent processing any backslash escapes in the replacement.
                translation = re.sub(
                    xml_escape(pattern), lambda _: element, translation,
                    count=1 if use_single_sub else 0)
        translation = self._polish_translation(translation)

        element_name = get_name(self.element)
        new_element = self._create_new_element(element_name, translation)

        # Add translation for table elements.
        group_elements = ('li', 'th', 'td', 'caption')
        if element_name in group_elements:
            if self.position == 'only':
                self._preserve_descendant_ids(new_element)
                self.element.addnext(new_element)
                self._safe_remove(self.element)
            new_element = self._create_new_element(
                'span', translation, excluding_attrs=['class'])
            if self.position in ['left', 'above']:
                if self.element.text is not None:
                    if self.position == 'above':
                        br = etree.SubElement(self.element, 'br')
                        br.tail = self.element.text
                        self.element.insert(0, br)
                    else:
                        new_element.tail = ' ' + self.element.text
                    self.element.text = None
                self.element.insert(0, new_element)
            else:
                if self.position == 'below':
                    self.element.append(etree.SubElement(self.element, 'br'))
                else:
                    children = self.element.getchildren()
                    if len(children) > 0:
                        element = children[-1]
                        if element.tail is not None:
                            element.tail += ' '
                        else:
                            element.tail = ' '
                    else:
                        self.element.text += ' '
                self.element.append(new_element)
            return

        text_elements = (
            'a', 'em', 'strong', 'small', 's', 'cite', 'q', 'time', 'samp',
            'i', 'b', 'u', 'mark', 'span', 'data', 'del', 'ins')
        is_text_element = element_name in text_elements

        # Add translation for left or right position.
        if self.position in ('left', 'right') and not is_text_element:
            self.element.addnext(self._create_table(new_element))
            self._safe_remove(self.element)
            return

        # Add translation for line breaks.
        line_break_tag = '{%s}br' % ns['x']
        original_br_list = list(self.element.iterdescendants(line_break_tag))
        translation_br_list = list(new_element.iterchildren(line_break_tag))
        if False and (len(original_br_list) == len(translation_br_list) > 0) and \
                self.position in ('below', 'above'):
            self._add_translation_for_line_breaks(
                new_element, original_br_list, translation_br_list)
            return

        parent_element = self.element.getparent()
        is_table_descendant = parent_element is not None and \
            get_name(parent_element) in group_elements

        parent_a_count = len([
            c for c in parent_element if get_name(c) == 'a'
        ]) if parent_element is not None else 0

        if self.position == 'only':
            self._preserve_descendant_ids(new_element)
            self.element.addnext(new_element)
            self._safe_remove(self.element)
            return

        # new_element.tag = 'span'
        if self.position in ('left', 'above'):
            # Add translation next to the element.
            self.element.addprevious(new_element)
            if is_text_element and (
                    is_table_descendant or (
                        element_name == 'a' and parent_a_count >= 2)):
                new_element.addnext(etree.Element('{%s}br' % ns['x']))
            elif is_text_element:
                new_element.tail = ' '
        else:
            # Add translation next to the element.
            self.element.addnext(new_element)
            if is_text_element and (
                    is_table_descendant or (
                        element_name == 'a' and parent_a_count >= 2)):
                if self.element.tail is not None:
                    new_element.tail = self.element.tail
                    self.element.tail = None
                self.element.addnext(etree.Element('{%s}br' % ns['x']))
            elif is_text_element:
                if self.element.tail is not None:
                    new_element.tail = self.element.tail
                self.element.tail = ' '

    def _preserve_descendant_ids(self, new_element):
        existing_ids = {
            d.get('id') for d in new_element.iter() if d.get('id')}
        candidate_ids = [
            d.get('id') for d in self.element.iterdescendants()
            if d.get('id')] + list(self.extra_preserved_ids)
        missing_ids = []
        for cid in candidate_ids:
            if cid not in existing_ids and cid not in missing_ids:
                missing_ids.append(cid)
        if missing_ids:
            orig_text = new_element.text
            new_element.text = None
            for idx, aid in enumerate(missing_ids):
                anchor = etree.Element('{%s}span' % ns['x'])
                anchor.set('id', aid)
                if idx == len(missing_ids) - 1 and orig_text is not None:
                    anchor.tail = orig_text
                new_element.insert(idx, anchor)

    def _add_translation_for_line_breaks(
            self, new_element, original_br_list, translation_br_list):
        text = new_element.text
        tail = None
        if self.position == 'below':
            for index, br in enumerate(original_br_list):
                translation_br = translation_br_list[index]
                wrapper = self._create_new_element(
                    'span', copy_attrs=False, excluding_attrs=['class'])
                # Get preceding siblings in reverse document order.
                for sibling in translation_br.itersiblings(preceding=True):
                    if get_name(sibling) == 'br':
                        break
                    wrapper.insert(0, sibling)
                wrapper.text = text if index == 0 else tail
                tail = translation_br.tail
                if wrapper.text or len(list(wrapper)) > 0:
                    new_br = etree.SubElement(self.element, 'br')
                    br.addprevious(new_br)
                    new_br.addnext(wrapper)
                # Handle the last br element in the translation simultaneously.
                if br == original_br_list[-1]:
                    # Ignore the last barely br element.
                    if translation_br.getnext() is None and (
                            tail is None or tail.strip() == ''):
                        continue
                    wrapper = self._create_new_element(
                        'span', copy_attrs=False, excluding_attrs=['class'])
                    for sibling in translation_br.itersiblings():
                        wrapper.append(sibling)
                    wrapper.text = tail
                    new_br = etree.SubElement(self.element, 'br')
                    self.element.append(new_br)
                    new_br.addnext(wrapper)
        else:
            for index, br in enumerate(original_br_list):
                translation_br = translation_br_list[index]
                wrapper = self._create_new_element(
                    'span', copy_attrs=False, excluding_attrs=['class'])
                for sibling in translation_br.itersiblings():
                    if get_name(sibling) == 'br':
                        break
                    wrapper.insert(0, sibling)
                wrapper.text = translation_br.tail
                if wrapper.text or len(list(wrapper)) > 0:
                    new_br = etree.SubElement(self.element, 'br')
                    new_br.tail = br.tail
                    br.tail = None
                    br.addnext(new_br)
                    new_br.addprevious(wrapper)
                if br == original_br_list[0]:
                    wrapper = self._create_new_element(
                        'span', copy_attrs=False, excluding_attrs=['class'])
                    if translation_br.getprevious() is None and (
                            text is None or text.strip() == ''):
                        continue
                    for sibling in translation_br.itersiblings(preceding=True):
                        wrapper.insert(0, sibling)
                    wrapper.text = new_element.text
                    new_br = etree.SubElement(self.element, 'br')
                    new_br.tail = self.element.text
                    self.element.text = None
                    self.element.insert(0, new_br)
                    new_br.addprevious(wrapper)

    def _create_table(self, translation=None):
        # table = self.element.makeelement('table', attrib={'width': '100%'})
        original = self._element_copy()
        table = etree.XML(
            '<table xmlns="{}" width="100%"></table>'.format(ns['x']))
        tr = etree.SubElement(table, 'tr')
        td_left = etree.SubElement(tr, 'td', attrib={'valign': 'top'})
        td_middle = etree.SubElement(tr, 'td')
        td_right = etree.SubElement(tr, 'td', attrib={'valign': 'top'})
        if self.column_gap is None:
            td_left.set('width', '45%')
            td_middle.set('width', '10%')
            td_right.set('width', '45%')
        else:
            unit, value = self.column_gap
            if unit == 'percentage':
                width = '%s%%' % round((100 - value) / 2)
                td_left.set('width', width)
                td_middle.set('width', '%s%%' % value)
                td_right.set('width', width)
            else:
                td_left.set('width', '50%')
                td_middle.text = '\xa0' * value
                td_right.set('width', '50%')
        if self.position == 'left':
            if translation is not None:
                td_left.append(translation)
            td_right.append(original)
        if self.position == 'right':
            td_left.append(original)
            if translation is not None:
                td_right.append(translation)
        return table


class Extraction:
    # List the necessary non-inline-level elements according to the HTML spec:
    # https://html.spec.whatwg.org/multipage/rendering.html#non-replaced-elements
    non_inline_elements = (
        'address', 'blockquote', 'dialog', 'div', 'figure', 'figcaption',
        'footer', 'header', 'legend', 'main', 'p', 'pre', 'search', 'article',
        'aside', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hgroup', 'nav',
        'section', 'dd', 'dl', 'dt', 'li', 'menu', 'ol', 'ul', 'table', 'caption',
        'colgroup', 'col', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th')

    def __init__(
            self, pages, priority_rules, rule_mode, filter_scope, filter_rules,
            ignore_rules):
        self.pages = pages
        self.priority_rules = priority_rules
        self.rule_mode = rule_mode
        self.filter_scope = filter_scope
        self.filter_rules = filter_rules
        self.ignore_rules = ignore_rules

        self.priority_patterns = []
        self.filter_patterns = []
        self.ignore_patterns = []

        self.load_priority_patterns()
        self.load_filter_patterns()
        self.load_ignore_patterns()

    def load_priority_patterns(self):
        default_selectors = [
            'p', 'pre', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote']
        self.priority_patterns = css_to_xpath(
            default_selectors + self.priority_rules)

    def load_filter_patterns(self):
        default_filter_rules = (
            r'^[-\d\s\.\'\\"‘’“”,=~!@#$%^&º*|≈<>?/`—…+:–_(){}[\]]+$',)
        patterns = [re.compile(rule) for rule in default_filter_rules]
        for rule in self.filter_rules:
            if self.rule_mode == 'normal':
                rule = re.compile(re.escape(rule), re.I)
            elif self.rule_mode == 'case':
                rule = re.compile(re.escape(rule))
            else:
                rule = re.compile(rule)
            patterns.append(rule)
        self.filter_patterns = patterns

    def load_ignore_patterns(self):
        default_selectors = ['pre', 'code']
        self.ignore_patterns = css_to_xpath(
            default_selectors + self.ignore_rules)

    def _is_code_class_element(self, element):
        cls = (element.get('class') or '').lower()
        if cls and any(
            h in cls for h in (
                'code-listing', 'codeblock', 'code-block', 'sourcecode',
                'programlisting', 'monospace')
        ):
            return True
        return False

    def get_sorted_pages(self):
        pages = []
        pattern = re.compile(r'\.(xhtml|html|htm|xml|xht)$')
        for page in self.pages:
            if isinstance(page.data, etree._Element) \
                    and pattern.search(page.href):
                pages.append(page)
        return sorted(pages, key=lambda page: sorted_mixed_keys(page.href))

    def get_elements(self):
        elements = []
        for page in self.get_sorted_pages():
            body = page.data.find('./x:body', namespaces=ns)
            elements.extend(self.extract_elements(page.id, body, []))
        return filter(self.filter_content, elements)

    def is_priority(self, element: etree._Element):
        for pattern in self.priority_patterns:
            if element.xpath(pattern, namespaces=ns):
                return True
        return False

    def is_inline_only(self, element: etree._Element):
        """The purpose of this method is to ensure that if the element contains
        only inline-level elements, it is regarded as a whole paragraph; there
        is no need to further separate its children.
        """
        for tag in self.non_inline_elements:
            if element.find(f'./x:{tag}', namespaces=ns) is not None:
                return False
        return True

    def need_ignore(self, element):
        if self._is_code_class_element(element):
            return True
        for pattern in self.ignore_patterns:
            if element.xpath(pattern, namespaces=ns):
                return True
        return False

    def extract_elements(self, page_id, root, elements=[]):
        """If the root matches the pattern, return an empty list; otherwise,
        just break the recursion without doing anything.
        """
        if self.need_ignore(root):
            return []
        for element in root.findall('./*'):
            if self.need_ignore(element):
                elements.append(PageElement(element, page_id, True))
                continue
            a_links = [
                c for c in element
                if isinstance(c.tag, str) and get_name(c) == 'a' and c.get('href')]
            if len(a_links) >= 2 and not (
                    element.text and element.text.strip()) and not any(
                    c.tail and c.tail.strip() for c in element) and not any(
                    isinstance(c.tag, str) and get_name(c) not in ('a', 'br', 'span')
                    for c in element):
                for idx in range(len(a_links) - 1):
                    nxt = a_links[idx].getnext()
                    if nxt is None or get_name(nxt) != 'br':
                        a_links[idx].addnext(
                            etree.Element('{%s}br' % ns['x']))
                for a_child in a_links:
                    elements.append(PageElement(
                        a_child, page_id, self.need_ignore(a_child)))
                continue
            element_has_content = False
            if self.is_priority(element) or self.is_inline_only(element) or (
                    element.text is not None and trim(element.text) != ''):
                element_has_content = True
            else:
                children = element.findall('./*')
                if children and self.is_priority(element):
                    element_has_content = True
                else:
                    for child in children:
                        if child.tail is not None and trim(child.tail) != '':
                            element_has_content = True
                            break
            if element_has_content:
                elements.append(PageElement(
                    element, page_id, self.need_ignore(element)))
            else:
                self.extract_elements(page_id, element, elements)
        # Return root if all children have no content
        return elements if elements else [
            PageElement(root, page_id, self.need_ignore(root))]

    def filter_content(self, element):
        # Ignore the element contains empty content
        content = element.get_text()
        if content == '':
            return False
        for entity in ('&lt;', '&gt;'):
            content = content.replace(entity, '')
        for pattern in self.filter_patterns:
            if pattern.search(content):
                element.set_ignored(True)
        # Filter HTML according to the rules
        if self.filter_scope == 'html':
            markup = element.get_raw()
            for pattern in self.filter_patterns:
                if pattern.search(markup):
                    element.set_ignored(True)
        return True


class ElementHandler:
    def __init__(self, placeholder, separator, position):
        self.placeholder = placeholder
        self.separator = separator
        self.position = position

        self.merge_length = 0
        self.target_direction = None

        self.translation_lang = None
        self.original_color = None
        self.translation_color = None
        self.column_gap = None

        self.remove_pattern = None
        self.reserve_pattern = None

        self.elements = {}
        self.originals = []

    def set_merge_length(self, length):
        self.merge_length = length

    def get_merge_length(self):
        return self.merge_length

    def set_target_direction(self, direction):
        self.target_direction = direction

    def set_translation_lang(self, lang):
        self.translation_lang = lang

    def set_original_color(self, color):
        self.original_color = color

    def set_translation_color(self, color):
        self.translation_color = color

    def set_column_gap(self, values):
        if isinstance(values, tuple) and len(values) == 2:
            self.column_gap = values

    def load_remove_rules(self, rules=[]):
        default_rules = ('rt', 'rp')
        self.remove_pattern = create_xpath(default_rules + tuple(rules))

    def load_reserve_rules(self, rules=[]):
        # Reserve the <br> element and inline code/monospace tags (<samp>, <tt>,
        # <code>, <kbd>, <var>) so identifiers & markup survive translation intact.
        default_rules = (
            'img', 'code', 'samp', 'tt', 'br', 'hr', 'sub', 'sup', 'kbd',
            'abbr', 'wbr', 'var', 'canvas', 'svg', 'script', 'style', 'math')
        self.reserve_pattern = create_xpath(default_rules + tuple(rules))

    def prepare_original(self, elements):
        count = 0
        for oid, element in enumerate(elements):
            element.set_placeholder(self.placeholder)
            element.set_position(self.position)
            element.set_target_direction(self.target_direction)
            element.set_translation_lang(self.translation_lang)
            element.set_original_color(self.original_color)
            element.set_translation_color(self.translation_color)
            if self.column_gap is not None:
                element.set_column_gap(self.column_gap)
            element.set_remove_pattern(self.remove_pattern)
            element.set_reserve_pattern(self.reserve_pattern)
            raw = element.get_raw()
            content = element.get_content()
            # Make sure the element does not contain empty content because it
            # may only contain ignored elements.
            if content.strip() == '':
                element.set_ignored(True)
            md5 = uid('%s%s' % (oid, content))
            attrs = element.get_attributes()
            if not element.ignored:
                self.elements[count] = element
                count += 1
            self.originals.append((
                oid, md5, raw, content, element.ignored, attrs,
                element.page_id))
        return self.originals

    def prepare_translation(self, paragraphs):
        translations = {}
        for paragraph in paragraphs:
            translations[paragraph.original] = paragraph.translation
        return translations

    def add_translations(self, paragraphs):
        translations = self.prepare_translation(paragraphs)
        for eid, element in self.elements.copy().items():
            if element.ignored:
                element.add_translation()
                continue
            original = element.get_content()
            translation = translations.get(original)
            if translation is None:
                element.add_translation()
                continue
            element.add_translation(translation)
            self.elements.pop(eid)


class ElementHandlerMerge(ElementHandler):
    def __init__(self, placeholder, separator, position):
        super().__init__(placeholder, separator, position)
        self.seq_elements: list[Element] = []
        self.seq_contents: list[str] = []

    def prepare_original(self, elements):
        raw = ''
        txt = ''
        oid = 0
        current_page_id = None
        for eid, element in enumerate(elements):
            self.elements[eid] = element
            if element.ignored:
                continue
            element.set_placeholder(self.placeholder)
            element.set_position(self.position)
            element.set_target_direction(self.target_direction)
            element.set_translation_lang(self.translation_lang)
            element.set_original_color(self.original_color)
            element.set_translation_color(self.translation_color)
            if self.column_gap is not None:
                element.set_column_gap(self.column_gap)
            element.set_remove_pattern(self.remove_pattern)
            element.set_reserve_pattern(self.reserve_pattern)
            code = element.get_raw()
            raw_content = element.get_content()
            self.seq_elements.append(element)
            self.seq_contents.append(raw_content.strip())
            content = raw_content + self.separator
            same_page = (
                current_page_id is None or element.page_id == current_page_id)
            if same_page and len(txt + content) < self.merge_length:
                raw += code + self.separator
                txt += content
                current_page_id = element.page_id
                continue
            elif txt:
                md5 = uid('%s%s' % (oid, txt))
                self.originals.append((oid, md5, raw, txt, False))
                oid += 1
            raw = code
            txt = content
            current_page_id = element.page_id
        md5 = uid('%s%s' % (oid, txt))
        if txt:
            self.originals.append((oid, md5, raw, txt, False))
        return self.originals

    def _normalize_paragraph(self, paragraph):
        if paragraph.original[-2:] != self.separator:
            pattern = re.compile(
                r'\s*%s\s*' % self.placeholder[1].format(r'(0|[^0]\d*)'))
            paragraph.original = pattern.sub(
                self.separator, paragraph.original)
            if paragraph.translation is not None:
                paragraph.translation = pattern.sub(
                    self.separator, paragraph.translation)

    def _dp_align(self, originals, translations, page_ids=None):
        M, K = len(originals), len(translations)
        if M == 0 or K == 0:
            return []
        if K == M:
            return [(i, i, translations[i]) for i in range(M)]
        if K > M:
            merged_tail = self.separator.join(translations[M - 1:])
            fixed = list(translations[:M - 1]) + [merged_tail]
            return [(i, i, fixed[i]) for i in range(M)]

        o_lens = [max(1, len(x.strip())) for x in originals]
        t_lens = [max(1, len(x.strip())) for x in translations]
        ratio = sum(t_lens) / max(1, sum(o_lens))

        pref = [0] * (M + 1)
        for i in range(M):
            pref[i + 1] = pref[i] + o_lens[i]

        end_clean = []
        for x in originals:
            s = x.strip()
            is_end = bool(re.search(r'[.?!:…"”’\)]\d*$', s)) or len(s) < 65
            end_clean.append(is_end)

        INF = 1e18
        dp = [[INF] * (M + 1) for _ in range(K + 1)]
        parent = [[0] * (M + 1) for _ in range(K + 1)]
        dp[0][0] = 0.0

        for j in range(1, K + 1):
            tj_len = t_lens[j - 1]
            for b in range(j, M - (K - j) + 1):
                best_cost = INF
                best_a = j - 1
                for a in range(j - 1, b):
                    prev = dp[j - 1][a]
                    if prev >= INF:
                        continue
                    grp_o_len = pref[b] - pref[a]
                    expected = grp_o_len * ratio
                    diff = abs(tj_len - expected)
                    cost = (diff / max(20.0, expected)) ** 2 * 100.0 + diff * 0.15
                    if a > 0 and not end_clean[a - 1]:
                        cost += 35.0
                    if page_ids is not None and page_ids[a] != page_ids[b - 1]:
                        cost += 5000.0
                    tot = prev + cost
                    if tot < best_cost:
                        best_cost = tot
                        best_a = a
                dp[j][b] = best_cost
                parent[j][b] = best_a

        groups = []
        curr_b = M
        for j in range(K, 0, -1):
            a = parent[j][curr_b]
            groups.append((a, curr_b - 1, translations[j - 1]))
            curr_b = a
        groups.reverse()
        return groups

    def align_paragraph(self, paragraph):
        self._normalize_paragraph(paragraph)
        originals = paragraph.original.strip().split(self.separator)
        if paragraph.translation is None:
            return list(zip(originals, [None] * len(originals)))
        pattern = re.compile('%s+' % self.separator)
        translation = pattern.sub(self.separator, paragraph.translation)
        translations: list[Any] = [
            t for t in translation.strip().split(self.separator) if t.strip()]
        if not translations:
            return list(zip(originals, [None] * len(originals)))
        groups = self._dp_align(originals, translations)
        if len(groups) == len(originals):
            return [(originals[a], t) for a, _, t in groups]
        # Fallback list mapping for unit tests calling align_paragraph directly
        result: list[Any] = [None] * len(originals)
        for a, b, t in groups:
            idx = a if self.position in ('above', 'left', 'right') else b
            result[idx] = t
        return list(zip(originals, result))

    def prepare_translation(self, paragraphs):
        translations = []
        for paragraph in paragraphs:
            translations.extend(self.align_paragraph(paragraph))
        return dict(translations)

    def _match_chunk_elements(self, originals, cursor):
        M = len(originals)
        N = len(self.seq_elements)
        stripped = [o.strip() for o in originals]
        if cursor + M <= N and self.seq_contents[cursor:cursor + M] == stripped:
            return self.seq_elements[cursor:cursor + M], cursor + M
        lo = cursor
        hi = min(N - M + 1, cursor + 120)
        for pos in range(lo, hi):
            if self.seq_contents[pos:pos + M] == stripped:
                return self.seq_elements[pos:pos + M], pos + M
        # Sequential per-item fallback if an intermediate element was skipped
        matched = []
        scan = cursor
        for orig_s in stripped:
            found = None
            for p in range(scan, min(N, scan + 30)):
                if self.seq_contents[p] == orig_s:
                    found = p
                    break
            if found is not None:
                matched.append(self.seq_elements[found])
                scan = found + 1
            else:
                matched.append(None)
        return matched, scan

    def add_translations(self, paragraphs):
        for eid, element in list(self.elements.items()):
            if element.ignored:
                element.add_translation()

        if not self.seq_elements:
            super().add_translations(paragraphs)
            return

        cursor = 0
        for paragraph in paragraphs:
            self._normalize_paragraph(paragraph)
            originals = paragraph.original.strip().split(self.separator)
            chunk_elems, cursor = self._match_chunk_elements(originals, cursor)

            if paragraph.translation is None or paragraph.translation.strip() == '':
                for el in chunk_elems:
                    if el is not None:
                        el.add_translation()
                continue

            pattern = re.compile('%s+' % self.separator)
            translation = pattern.sub(self.separator, paragraph.translation)
            translations = [
                t for t in translation.strip().split(self.separator) if t.strip()]
            if not translations:
                translations = [paragraph.translation.strip()]

            page_ids = [
                el.page_id if el is not None else None for el in chunk_elems]
            groups = self._dp_align(originals, translations, page_ids)

            for a, b, trans_text in groups:
                grp_elems = [
                    chunk_elems[r] for r in range(a, b + 1)
                    if chunk_elems[r] is not None]
                if not grp_elems:
                    continue
                if len(grp_elems) == 1:
                    grp_elems[0].add_translation(trans_text)
                    continue
                if not all(isinstance(el, PageElement) for el in grp_elems):
                    grp_elems[0].add_translation(trans_text)
                    for el in grp_elems[1:]:
                        if isinstance(el, PageElement) and self.position == 'only':
                            el.remove_merged_original()
                        else:
                            el.add_translation()
                    continue

                if self.position == 'only':
                    head = grp_elems[0]
                    head.merged_reserve_groups = [
                        el.reserve_elements for el in grp_elems]
                    extra_ids = []
                    for el in grp_elems[1:]:
                        eid_attr = el.element.get('id')
                        if eid_attr:
                            extra_ids.append(eid_attr)
                        for d in el.element.iterdescendants():
                            did = d.get('id')
                            if did:
                                extra_ids.append(did)
                    head.extra_preserved_ids = extra_ids
                    head.add_translation(trans_text)
                    for el in grp_elems[1:]:
                        el.remove_merged_original()
                elif self.position == 'above':
                    grp_elems[0].add_translation(trans_text)
                    for el in grp_elems[1:]:
                        el.add_translation()
                else:
                    for el in grp_elems[:-1]:
                        el.add_translation()
                    grp_elems[-1].add_translation(trans_text)


def get_srt_elements(path, encoding):
    elements = []
    content = open_file(path, encoding)
    for section in content.strip().split('\n\n'):
        lines = section.split('\n')
        number = lines.pop(0)
        time = lines.pop(0)
        content = '\n'.join(lines)
        elements.append(SrtElement([number, time, content]))
    return elements


def get_pgn_elements(path, encoding):
    pattern = re.compile(r'\{[^}]*[a-zA-z][^}]*\}')
    originals = pattern.findall(open_file(path, encoding))
    return [PgnElement([original, None]) for original in originals]


def get_metadata_elements(metadata):
    config = get_config()
    enable_translation = config.get(
        'ebook_metadata.metadata_translation', False)
    elements = []
    names = (
        'title', 'creator', 'publisher', 'rights', 'subject', 'contributor',
        'description')
    pattern = re.compile(r'[a-zA-Z]+')
    for key in metadata.iterkeys():
        if key not in names:
            continue
        items = getattr(metadata, key)
        for item in items:
            if pattern.search(item.content) is None:
                continue
            element = MetadataElement(
                item, page_id='content.opf', ignored=not enable_translation)
            elements.append(element)
    return elements


def get_toc_elements(nodes, elements=[]):
    """Be aware that elements should not overlap with existing data."""
    for node in nodes:
        elements.append(TocElement(node, 'toc.ncx'))
        if len(node.nodes) > 0:
            get_toc_elements(node.nodes, elements)
    return elements


def get_page_elements(pages):
    config = get_config()
    priority_rules = config.get('priority_rules')
    rule_mode = config.get('rule_mode')
    filter_scope = config.get('filter_scope')
    filter_rules = config.get('filter_rules', [])
    ignore_rules = config.get('ignore_rules', config.get('element_rules', []))
    extraction = Extraction(
        pages, priority_rules, rule_mode, filter_scope, filter_rules,
        ignore_rules)
    return extraction.get_elements()


def get_element_handler(placeholder, separator, direction):
    config = get_config()
    position_alias = {'before': 'above', 'after': 'below'}
    position = config.get('translation_position') or 'below'
    position = position_alias.get(position) or position
    handler = ElementHandler(placeholder, separator, position)
    if config.get('merge_enabled'):
        handler = ElementHandlerMerge(placeholder, separator, position)
        handler.set_merge_length(config.get('merge_length'))
    handler.set_target_direction(direction)
    column_gap = config.get('column_gap') or {}
    gap_type = column_gap.get('_type')
    if gap_type is not None and gap_type in column_gap.keys():
        handler.set_column_gap((gap_type, column_gap.get(gap_type)))
    handler.set_original_color(config.get('original_color'))
    handler.set_translation_color(config.get('translation_color'))
    handler.load_remove_rules(
        config.get('ignore_rules', config.get('element_rules', [])))
    handler.load_reserve_rules(config.get('reserve_rules', []))
    return handler
