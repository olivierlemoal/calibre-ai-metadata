import shutil
import tempfile
import unittest

from calibre.ebooks.metadata.book.base import Metadata
from calibre.library import db as open_db
from calibre.utils.date import parse_only_date

from calibre_plugins.ai_metadata.library import accepted_values, apply, book_snapshot, current_values, diff, doubtful_fields, review_pair


class LibraryTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.legacy = open_db(self.tmp)
        self.db = self.legacy.new_api
        mi = Metadata('The Left Hand of Darkness', ['Ursula K. Le Guin'])
        mi.tags = ['Science Fiction', 'Classics']
        mi.series, mi.series_index = 'Hainish Cycle', 4
        mi.publisher = 'Ace Books'
        mi.languages = ['eng']
        mi.set_identifiers({'isbn': '9780441478125', 'goodreads': '18423'})
        mi.pubdate = parse_only_date('1969-03-01')
        self.book = self.db.create_book_entry(mi)
        other = Metadata('The Dispossessed', ['Ursula K. Le Guin'])
        other.tags = ['Science Fiction']
        other.publisher = 'Harper & Row'
        self.other = self.db.create_book_entry(other)

    def tearDown(self):
        self.legacy.close()
        shutil.rmtree(self.tmp)

    def changed(self, changes, book=None):
        return {field: new for field, _old, new in diff(self.db, book or self.book, changes)}

    # Proposals

    def test_case_only_tag_proposal_is_not_a_change(self):
        self.assertEqual(self.changed({'tags': ['classics', 'science fiction']}), {})

    def test_proposed_tags_reuse_existing_spelling(self):
        self.assertEqual(self.changed({'tags': ['science fiction', 'Gender']}), {'tags': ['Science Fiction', 'Gender']})

    def test_series_and_publisher_reuse_existing_spelling(self):
        self.assertEqual(self.changed({'series': 'hainish cycle', 'publisher': 'harper & row'}), {'publisher': 'Harper & Row'})

    def test_invalid_proposals_are_ignored(self):
        for changes in ({'series_index': 'nan'}, {'series_index': -1}, {'series_index': 'two'}, {'pubdate': 'someday'},
                        {'pubdate': 'March 1970'}, {'pubdate': '1970-13'}, {'title': ''}, {'authors': []}, {'identifiers': 'isbn:123'},
                        {'identifiers': {'isbn': '9780441007319'}}):
            with self.subTest(changes=changes):
                self.assertEqual(self.changed(changes), {})

    def test_identifiers_are_merged_and_empty_values_remove(self):
        self.assertEqual(self.changed({'identifiers': {'ISBN': '9780441007318', 'goodreads': ''}}),
                         {'identifiers': {'isbn': '9780441007318'}})

    def test_proposed_isbn_is_normalized(self):
        self.assertEqual(self.changed({'identifiers': {'isbn': '978-0-441-00731-8'}})['identifiers']['isbn'], '9780441007318')

    def test_partial_pubdate_keeps_current_day_or_takes_the_first(self):
        for value, expected in (('1969', None), ('1969-03', None), ('1970', '1970-01-01'), ('1969-07', '1969-07-01')):
            with self.subTest(value=value):
                self.assertEqual(self.changed({'pubdate': value}).get('pubdate'), expected)

    # Provenance

    def doubts(self, changes, sources, excerpt=None, web_search=True, catalog=None):
        snapshot = book_snapshot(self.db, self.book)
        if excerpt:
            snapshot['excerpt'] = excerpt
        if catalog:
            snapshot['catalog'] = catalog
        return doubtful_fields(diff(self.db, self.book, changes), sources, snapshot, web_search)

    def test_values_claimed_from_the_excerpt_must_be_written_in_it(self):
        excerpt = {'start': 'LA MAIN GAUCHE DE LA NUIT\nÉDITIONS ROBERT LAFFONT\nCycle de l\'Ekumen, tome 2.1', 'end': 'ISBN 978-0-441-00731-8\nDépôt légal : mars 1971'}
        changes = {'title': 'La Main gauche de la nuit', 'publisher': 'Éditions Robert Laffont', 'pubdate': '1971-03',
                   'identifiers': {'isbn': '9780441007318'}, 'series': 'Ekumen', 'series_index': 2.1}
        self.assertEqual(self.doubts(changes, dict.fromkeys(changes, 'excerpt'), excerpt), {})
        wrong = {'publisher': 'Ace Books Inc', 'series_index': 1, 'identifiers': {'isbn': '9782253023807'}, 'pubdate': '1972'}
        self.assertEqual(self.doubts(wrong, dict.fromkeys(wrong, 'excerpt'), excerpt), dict.fromkeys(wrong, 'not_in_excerpt'))
        self.assertEqual(self.doubts({'publisher': 'Gallimard'}, {'publisher': 'excerpt'}), {'publisher': 'not_in_excerpt'})

    def test_values_claimed_from_the_metadata_must_be_written_in_it(self):
        self.db.set_field('comments', {self.book: '<p>First published by <b>Gollancz</b> in 1978.</p>'})
        changes = {'title': 'Left Hand of Darkness', 'publisher': 'Gollancz', 'pubdate': '1978', 'series_index': 4.5}
        self.assertEqual(self.doubts(changes, dict.fromkeys(changes, 'metadata')), {'series_index': 'not_in_metadata'})
        self.assertEqual(self.doubts({'publisher': 'Orion'}, {'publisher': 'metadata'}), {'publisher': 'not_in_metadata'})

    def test_values_claimed_from_the_catalog_must_be_in_its_records(self):
        catalog = [{'title': 'The Left Hand of Darkness', 'publisher': 'Ace', 'pubdate': '1969-03-01'},
                   {'title': 'The Left Hand of Darkness', 'publisher': 'Gollancz', 'pubdate': '1978-06-01', 'identifiers': {'isbn': '978-0-441-00731-8'}}]
        changes = {'publisher': 'Gollancz', 'pubdate': '1978-06', 'identifiers': {'isbn': '9780441007318'}}
        self.assertEqual(self.doubts(changes, dict.fromkeys(changes, 'catalog'), catalog=catalog), {})
        self.assertEqual(self.doubts({'publisher': 'Orion'}, {'publisher': 'catalog'}, catalog=catalog), {'publisher': 'not_in_catalog'})
        self.assertEqual(self.doubts({'publisher': 'Gollancz'}, {'publisher': 'catalog'}), {'publisher': 'not_in_catalog'})
        # Catalog records are not the book's own metadata.
        self.assertEqual(self.doubts({'publisher': 'Gollancz'}, {'publisher': 'metadata'}, catalog=catalog), {'publisher': 'not_in_metadata'})

    def test_web_source_without_web_search_comes_from_memory(self):
        self.assertEqual(self.doubts({'publisher': 'Gollancz'}, {'publisher': 'web'}), {})
        self.assertEqual(self.doubts({'publisher': 'Gollancz'}, {'publisher': 'web'}, web_search=False), {'publisher': 'knowledge'})

    def test_only_facts_from_memory_or_without_source_are_doubtful(self):
        changes = {'tags': ['Gender'], 'title_sort': 'Left Hand', 'publisher': 'Gollancz', 'series_index': 5, 'title': 'Left Hand', 'series': ''}
        sources = {'tags': 'knowledge', 'title_sort': 'knowledge', 'publisher': 'knowledge', 'title': 'web', 'series': 'metadata'}
        self.assertEqual(self.doubts(changes, sources), {'publisher': 'knowledge', 'series_index': 'unsourced'})
        self.assertEqual(self.doubts({'publisher': 'Gollancz'}, 'garbage'), {'publisher': 'unsourced'})

    def test_language_names_are_canonicalized(self):
        self.assertEqual(self.changed({'languages': ['fr']}), {'languages': ['fra']})

    # Writes

    def test_case_variants_do_not_rename_items_library_wide(self):
        apply(self.db, self.book, {'tags': ['science fiction'], 'publisher': 'harper & row'})
        self.assertIn('Science Fiction', self.db.all_field_names('tags'))
        self.assertNotIn('science fiction', self.db.all_field_names('tags'))
        self.assertEqual(self.db.field_for('publisher', self.other), 'Harper & Row')

    def test_author_case_fix_applies_to_every_book_of_that_author(self):
        apply(self.db, self.book, {'authors': ['Ursula K. le Guin']})
        self.assertEqual(self.db.field_for('authors', self.other), ('Ursula K. le Guin',))

    def test_explicit_sorts_survive_title_and_author_changes(self):
        apply(self.db, self.book, {
            'title': 'La Main gauche de la nuit', 'title_sort': 'Main gauche de la nuit, La',
            'authors': ['Ursula Le Guin'], 'author_sort': 'Le Guin, Ursula',
        })
        cur = current_values(self.db, self.book)
        self.assertEqual((cur['title_sort'], cur['author_sort']), ('Main gauche de la nuit, La', 'Le Guin, Ursula'))

    def test_series_and_pubdate_can_be_cleared(self):
        apply(self.db, self.book, {'series': '', 'pubdate': ''})
        cur = current_values(self.db, self.book)
        self.assertEqual((cur['series'], cur['pubdate']), ('', ''))

    def test_pubdate_keeps_its_day_at_month_and_year_boundaries(self):
        for day in ('1971-01-01', '1971-03-31'):
            with self.subTest(day=day):
                rows = diff(self.db, self.book, {'pubdate': day})
                self.assertEqual(review_pair(self.db, self.book, rows)[1].pubdate.astimezone().date().isoformat(), day)
                apply(self.db, self.book, {'pubdate': day})
                self.assertEqual(current_values(self.db, self.book)['pubdate'], day)

    # Review round trip

    def test_review_round_trip_writes_exactly_the_proposed_changes(self):
        rows = diff(self.db, self.book, {'tags': ['Science Fiction', 'Gender'], 'title_sort': 'Left Hand of Darkness, The',
                                         'pubdate': '1969-03-15', 'series': ''})
        old, new = review_pair(self.db, self.book, rows)
        self.assertEqual(accepted_values(self.db, self.book, old), {})
        values = accepted_values(self.db, self.book, new)
        self.assertEqual(values, {field: value for field, _old, value in rows})
        apply(self.db, self.book, values)
        self.assertEqual(diff(self.db, self.book, {field: value for field, _old, value in rows}), [])
