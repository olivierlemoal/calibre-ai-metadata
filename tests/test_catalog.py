import unittest
from datetime import datetime

from calibre.ebooks.metadata.book.base import Metadata
from calibre.utils.date import UNDEFINED_DATE, utc_tz

from calibre_plugins.ai_metadata.catalog import DESCRIPTION, record


class RecordTest(unittest.TestCase):

    def test_record_keeps_the_filled_fields_only(self):
        mi = Metadata('The Left Hand of Darkness', ['Ursula K. Le Guin'])
        mi.publisher = 'Gollancz'
        mi.pubdate = datetime(1978, 6, 1, 12, tzinfo=utc_tz)
        mi.set_identifiers({'isbn': '9780575094185'})
        mi.comments = '<p>' + 'Winter. ' * 100 + '</p>'
        ans = record(mi)
        self.assertEqual(ans['pubdate'], '1978-06-01')
        self.assertEqual(ans['identifiers'], {'isbn': '9780575094185'})
        self.assertEqual(len(ans['description']), DESCRIPTION)
        self.assertEqual(set(ans), {'title', 'authors', 'publisher', 'pubdate', 'identifiers', 'description'})

    def test_undefined_date_and_index_without_series_are_dropped(self):
        mi = Metadata('Untitled', ['Someone'])
        mi.pubdate, mi.series_index = UNDEFINED_DATE, 3
        self.assertEqual(record(mi), {'title': 'Untitled', 'authors': ['Someone']})
