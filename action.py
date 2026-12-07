from functools import partial

from qt.core import QDialog, QIcon, QMenu

from calibre.ai import AICapabilities
from calibre.ai.prefs import plugin_for_purpose, pref_for_provider
from calibre.ai.prefs import prefs as ai_prefs
from calibre.gui2 import Dispatcher, error_dialog, info_dialog, warning_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.gui2.threaded_jobs import ThreadedJob
from calibre.utils.localization import ui_language_as_english

from calibre_plugins.ai_metadata import config
from calibre_plugins.ai_metadata.catalog import catalog_records, worker_env
from calibre_plugins.ai_metadata.excerpt import book_excerpt, excerpt_source
from calibre_plugins.ai_metadata.library import accepted_values, apply, book_snapshot, diff, doubtful_fields, library_context, review_pair
from calibre_plugins.ai_metadata.worker import build_prompt, run_calibre_ai

load_translations()

TITLE = _('AI metadata')
# Keeps each answer well below provider output-token limits.
BATCH_SIZE = 10
# Excerpts and catalog records each add about 1.5k tokens per book.
LARGE_BATCH_SIZE = 5


def make_prompt(books, sources, catalog_env, instructions, context, language, localized_notes, abort, progress):
    '''catalog_env: environment for the catalog lookups, None to skip them. progress(msg, steps): see run_calibre_ai().'''
    if sources:
        progress(_('reading the book files'))
    for book, path in zip(books, sources):
        excerpt = book_excerpt(path) if path else None
        if excerpt:
            book['excerpt'] = excerpt
    if catalog_env is not None:
        done = 0

        def looked_up(steps=1):
            nonlocal done
            done += steps
            progress(_('looking up the books in the metadata sources ({0}/{1})').format(done, len(books)), steps)
        looked_up(0)
        for book, records in zip(books, catalog_records(books, catalog_env, abort, looked_up)):
            if records:
                book['catalog'] = records
    return build_prompt(instructions, context, books, language, localized_notes)


class AIMetadataAction(InterfaceAction):
    # Not translated: identifies the action in calibre's toolbar/menu layouts.
    name = 'AI metadata'
    action_spec = (TITLE, None, _('Rework metadata and tags of the selected books with AI'), None)
    action_type = 'current'
    dont_add_to = frozenset(['context-menu-device', 'toolbar-device', 'menubar-device'])

    def genesis(self):
        self.qaction.setIcon(QIcon.ic('ai.png'))
        self.qaction.triggered.connect(self.start)
        menu = QMenu(self.gui)
        self.create_menu_action(menu, 'ai-metadata-config', _('Configure…'), triggered=self.show_config)
        self.qaction.setMenu(menu)

    def show_config(self):
        self.interface_action_base_plugin.do_user_config(self.gui)

    def start(self):
        book_ids = list(self.gui.library_view.get_selected_ids())
        if not book_ids:
            return info_dialog(self.gui, TITLE, _('Select the books to rework first.'), show=True)
        plugin = plugin_for_purpose(AICapabilities.text_to_text)
        if plugin is None or not plugin.is_ready_for_use:
            error_dialog(self.gui, TITLE, _('No AI provider is configured: set one up in the "AI provider" tab.'), show=True)
            return self.show_config()

        library_path = self.gui.current_db.library_path
        db = self.gui.current_db.new_api
        context = library_context(db)
        language = ui_language_as_english()
        # Same setting as calibre's own AI features ("respond in the UI language").
        localized_notes = ai_prefs()['llm_localized_results'] == 'always'
        send_excerpts = config.prefs['send_excerpts']
        catalog_env = worker_env() if config.prefs['consult_catalog'] else None
        # calibre's OpenAI backend searches the web unless disabled, the others only when enabled, and local ones never.
        web_search = bool(pref_for_provider(plugin.name, 'allow_web_searches', plugin.name == 'OpenAI'))
        size = LARGE_BATCH_SIZE if send_excerpts or catalog_env is not None else BATCH_SIZE
        batches, snapshots = [], {}
        for n in range(0, len(book_ids), size):
            ids = book_ids[n:n + size]
            books = [book_snapshot(db, i) for i in ids]
            snapshots.update(zip(ids, books))
            sources = [excerpt_source(db, i) for i in ids] if send_excerpts else []
            batches.append((ids, partial(make_prompt, books, sources, catalog_env, config.instructions(), context, language, localized_notes)))
        count = len(book_ids)
        extras = [name for enabled, name in ((send_excerpts, _('book text')), (catalog_env is not None, _('metadata sources'))) if enabled]
        # The options that make the run slower, so that a slow job explains itself.
        extras = ' ' + _('(with {})').format(', '.join(extras)) if extras else ''
        job = ThreadedJob(
            'ai_metadata', ngettext('{title}: {count} book via {provider}', '{title}: {count} books via {provider}', count).format(
                title=TITLE, count=count, provider=plugin.name) + extras,
            run_calibre_ai, (batches, plugin, catalog_env is not None), {},
            Dispatcher(partial(self.job_done, library_path, book_ids, snapshots, web_search)))
        self.gui.job_manager.run_threaded_job(job)
        self.gui.status_bar.show_message(ngettext(
            '{provider} is reviewing {count} book…', '{provider} is reviewing {count} books…', count).format(provider=plugin.name, count=count) + extras, 5000)

    def job_done(self, library_path, book_ids, snapshots, web_search, job):
        if job.failed:
            return self.gui.job_exception(job, dialog_title=_('{title} failed').format(title=TITLE))
        db = self.gui.current_db.new_api
        if self.gui.current_db.library_path != library_path:
            return error_dialog(self.gui, TITLE, _('The library was switched while the AI was running; proposal discarded.'), show=True)

        from calibre_plugins.ai_metadata.review import ReviewDialog
        answers = {}
        for entry in job.result['books']:
            try:
                answers[int(entry['id'])] = entry
            except (KeyError, TypeError, ValueError):
                continue
        failed = {book_id: (err['error'].splitlines() or [''])[0] for err in job.result['errors'] for book_id in err['book_ids']}
        pairs, notes, doubts, unchanged, problems = {}, {}, {}, [], []
        for book_id in book_ids:
            if not db.has_id(book_id):
                continue
            title = db.field_for('title', book_id)
            entry = answers.get(book_id)
            if book_id in failed or entry is None:
                reason = failed.get(book_id) or _('the AI returned nothing for this book')
                problems.append(f'{title}: {reason}')
                continue
            changes = entry.get('changes') or {}
            rows = diff(db, book_id, changes) if isinstance(changes, dict) else []
            note = str(entry.get('notes') or '')
            if rows:
                pairs[book_id] = review_pair(db, book_id, rows)
                notes[book_id] = note
                # make_prompt() added the excerpt to the snapshot in the job thread.
                doubts[book_id] = doubtful_fields(rows, entry.get('sources'), snapshots[book_id], web_search)
            else:
                unchanged.append(f'{title}: {note}')

        if problems:
            warning_dialog(self.gui, TITLE, ngettext(
                'The AI could not review {count} book.', 'The AI could not review {count} books.', len(problems)).format(count=len(problems)),
                det_msg='\n'.join(problems), show=True)
        if not pairs:
            if unchanged:
                info_dialog(self.gui, TITLE, _('The AI proposes no change.'), det_msg='\n'.join(unchanged), show=True)
            return
        d = ReviewDialog(self.gui, pairs, notes, doubts)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        updated = []
        for book_id, (_changed, mi) in d.accepted_map.items():
            values = accepted_values(db, book_id, mi) if mi is not None else None
            if values:
                apply(db, book_id, values)
                updated.append(book_id)
        if d.mark_rejected and d.rejected_ids:
            self.gui.current_db.data.set_marked_ids(d.rejected_ids)
        if updated:
            self.gui.iactions['Edit Metadata'].refresh_gui(updated, covers_changed=False)
            self.gui.status_bar.show_message(ngettext(
                '{title}: updated {count} book', '{title}: updated {count} books', len(updated)).format(title=TITLE, count=len(updated)), 5000)
