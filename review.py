from calibre.gui2 import question_dialog
from calibre.gui2.metadata.diff import CompareMany

from calibre_plugins.ai_metadata.library import REVIEW_FIELDS

load_translations()


# Review widget holding each factual field.
WIDGET = {'series_index': 'series'}


class ReviewDialog(CompareMany):
    '''calibre's "Review downloaded metadata" dialog, with the AI notes and the values to double-check for the current book.'''

    def __init__(self, gui, pairs, notes, doubts):
        # Read by show_current_item(), which CompareMany.__init__ already calls.
        self.pairs, self.notes, self.doubts = pairs, notes, doubts
        self.reasons = {
            'knowledge': _("from the AI's memory"),
            'not_in_excerpt': _('not found in the book text'),
            'not_in_catalog': _('not found in the catalog records'),
            'not_in_metadata': _('not found in the current metadata'),
            'unsourced': _('no source given'),
        }
        self.labels = {}
        self.intro = _('Proposed metadata on the left (editable), current metadata on the right.')
        super().__init__(
            list(pairs), pairs.__getitem__, gui.current_db.field_metadata, parent=gui,
            window_title=_('AI metadata'),
            reject_button_tooltip=_('Discard the AI changes for this book'),
            accept_all_tooltip=_('Accept the AI changes for all remaining books'),
            reject_all_tooltip=_('Discard the AI changes for all remaining books'),
            revert_tooltip=_('Discard the AI value for: %s'),
            intro_msg=self.intro,
            action_button=(_('&View book'), 'view.png', gui.iactions['View'].view_historical),
            db=gui.current_db, fields=REVIEW_FIELDS, blank_as_equal=False, datetime_fmt='d MMMM yyyy',
        )

    def show_current_item(self):
        super().show_current_item()
        book_id = self.ids[0]
        note = self.notes.get(book_id)
        self.la.setText(self.intro + '\n\n' + _('AI notes: {}').format(note) if note else self.intro)
        reasons = {}
        for field, reason in self.doubts.get(book_id, {}).items():
            reasons.setdefault(WIDGET.get(field, field), self.reasons[reason])
        # The same label widgets are reused for every book.
        for field, w in self.compare_widget.widgets.items():
            label = self.labels.setdefault(field, w.label.text())
            reason = reasons.get(field)
            w.label.setText(f'{label.removesuffix(":")} ({reason}):' if reason else label)
            w.label.setToolTip(_('Check this value before accepting it') if reason else '')

    def accept_all_remaining(self):
        # The current book is on screen; the following ones would be accepted unseen.
        count = sum(len({WIDGET.get(f, f) for f in self.doubts.get(book_id, ())}) for book_id in self.ids[1:])
        if count and not question_dialog(self, _('Accept all remaining books'), ngettext(
                'The books not reviewed yet contain {count} value that needs checking. Accept them anyway?',
                'The books not reviewed yet contain {count} values that need checking. Accept them anyway?',
                count).format(count=count), default_yes=False):
            return
        super().accept_all_remaining()
