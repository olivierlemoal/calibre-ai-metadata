'''Records from calibre's metadata sources (Google Books, Amazon…), fetched like calibre's "Download metadata".'''
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

from calibre.utils.html2text import html2text

from calibre_plugins.ai_metadata.library import iso_date

# The best ranked records only: the following ones are usually other books.
MAX_RECORDS = 3
DESCRIPTION = 400
# Each lookup runs in its own process; more of them get the requests throttled by the sources.
WORKERS = 3


def worker_env():
    '''Environment for the lookup processes. Call it in the GUI thread.

    Since calibre 9.18 some sources (Amazon) load pages in a browser owned by the GUI process.'''
    try:
        from calibre.web.automate.metadata import env_for_metadata_jobs
    except ImportError:
        return {}
    return env_for_metadata_jobs()


def catalog_records(books, env, abort):
    '''[[record, ...] for each book_snapshot()]; a book whose lookup fails or is aborted gets [].'''
    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(lambda book: _lookup(book, env, abort), books))


def _lookup(book, env, abort):
    from calibre.ebooks.metadata.opf2 import OPF
    from calibre.utils.ipc.simple_worker import WorkerError, fork_job

    try:
        # The process calibre itself uses to download metadata for a single book.
        res = fork_job('calibre.ebooks.metadata.sources.worker', 'single_identify',
                       (book['title'], book['authors'], book['identifiers']), no_output=True, abort=abort, env=env)
    except WorkerError:
        return []
    if res['result'] is None:
        return []
    return [record(OPF(BytesIO(opf), populate_spine=False).to_book_metadata()) for opf in res['result'][0][:MAX_RECORDS]]


def record(mi):
    '''The useful, non-empty fields of a downloaded Metadata.'''
    ans = {
        'title': mi.title,
        'authors': list(mi.authors),
        'publisher': mi.publisher,
        'pubdate': iso_date(mi.pubdate),
        'series': mi.series,
        'series_index': mi.series_index if mi.series else None,
        'languages': list(mi.languages),
        'identifiers': dict(mi.identifiers),
        'tags': list(mi.tags),
        'description': html2text(mi.comments).strip()[:DESCRIPTION] if mi.comments else '',
    }
    return {k: v for k, v in ans.items() if v}
