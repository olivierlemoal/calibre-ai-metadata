import json
import re

load_translations()

DEFAULT_INSTRUCTIONS = '''\
You curate metadata in the user's calibre library. Conventions:
- Tags: a controlled vocabulary. Reuse existing tags exactly as spelled (see the vocabulary below) and follow its style (granularity, hierarchy such as "Fiction.Fantasy" if used). 1 to 3 tags per book, combinable (e.g. Economics + Politics). Create a new tag only when no existing one fits, and justify it in notes. Never use vendor/BISAC categories, dates or sentences as tags.
- Authors: "Firstname Lastname", one entry per person, no commas, proper capitalization and diacritics. Reuse the spelling already used in the library for the same person. Organizations stay as is. Drop placeholders such as "Unknown", "Various" or "Collectif" when the real authors are known.
- author_sort: "Lastname, Firstname", with particles placed per the author's language conventions ("Beauvoir, Simone de", "De Decker, Kris"); organizations unchanged.
- Title: the real title of this edition, without series name, volume number, author name, edition suffixes such as "(French Edition)" or file-name junk.
- title_sort: leading article moved to the end, according to the book language ("Photographer's Eye, The", "bruit et la fureur, Le").
- Series: only real series. Reuse existing series names exactly. series_index is the volume number (decimal sub-indices like 2.1 are fine when the series already uses them).
- Languages: ISO 639-2 codes of the actual text (eng, fra, deu...). Editions of the same work in different languages are distinct books, each with its own language and publisher.
- Publisher, pubdate (this edition, YYYY-MM-DD) and ISBN of this edition: verify them, leave them unchanged when unsure.
'''

FIELDS = ('title', 'title_sort', 'authors', 'author_sort', 'tags', 'series', 'series_index',
          'publisher', 'pubdate', 'languages', 'identifiers')

CONTRACT = '''\
# Task
Review the books below and propose metadata corrections.
The calibre GUI applies your proposal after the user reviews it.
If you can search the web, use it to verify facts. Never guess an ISBN, publisher or date: leave the field unchanged when unsure.

# Library context
Tags in use (name: book count):
{tags}
New tags use the language of these tags, or {language} if there are none.

Series in use (name: book count):
{series}

Authors in the library:
{authors}

# Books
{book_notes}```json
{books}
```

# Answer format
Your final answer MUST be ONE fenced ```json block and nothing else, shaped like:
{{"books": [{{"id": 209, "changes": {{"tags": ["Science Fiction", "Politics"], "publisher": "Tor Books"}}, "sources": {{"tags": "metadata", "publisher": "excerpt"}}, "notes": "short justification"}}]}}
Allowed keys in "changes": title, title_sort, authors (list), author_sort, tags (complete list), series ("" removes it), series_index (number), publisher, pubdate (YYYY-MM-DD, or YYYY-MM / YYYY when the day or month is unknown; never invent them), languages (list of ISO 639-2 codes), identifiers (object of identifiers to add or replace, e.g. {{"isbn": "978..."}}; "" removes one).
"sources" maps every key of "changes" to where its value comes from: "excerpt" (written in this book's excerpt), "catalog" (taken from one of this book's catalog records), "web" (found by a web search), "metadata" (derived from the book's current metadata or description), "knowledge" (your own knowledge of this book). Values from "knowledge" are welcome but shown to the user as needing a check, so report sources honestly.
Only include fields whose value must change. Include every book, with empty "changes" when it is already correct.
'''


def build_prompt(instructions, context, books, language, localized_notes):
    '''language: calibre UI language in English ("French"), for new tags in an untagged library and for notes.'''
    def counts(d):
        return '\n'.join(f'- {k}: {v}' for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0].lower()))) or '(none)'
    book_notes = ''
    if any('excerpt' in b for b in books):
        book_notes = ('Some books include "excerpt": text from the start and the end of the book file (title page, copyright page, colophon). '
                      'Trust it over your memory for the title, authors, publisher, date and ISBN of this edition.\n')
    if any('catalog' in b for b in books):
        book_notes += ('Some books include "catalog": records found for the book in online catalogs (Google Books, Amazon...), best match first. '
                       'They may describe another book or another edition: use the record matching this edition (check it against the excerpt when there is one), '
                       'prefer it over your memory, and never mix facts from different records.\n')
    ans = instructions.strip() + '\n\n' + CONTRACT.format(
        tags=counts(context['tags']),
        language=language,
        series=counts(context['series']),
        authors=', '.join(sorted(context['authors'], key=str.lower)),
        book_notes=book_notes,
        books=json.dumps(books, ensure_ascii=False, indent=1),
    )
    if localized_notes:
        ans += f'Write "notes" in {language}.\n'
    return ans


class Aborted(Exception):
    pass


def _chat(plugin, prompt, log, abort, on_answers):
    '''on_answers(count) is called as the streamed answer reaches more books.'''
    from calibre.ai import ChatMessage

    content, answers = '', 0
    for r in plugin.text_chat((ChatMessage(prompt),)):
        if abort is not None and abort.is_set():
            raise Aborted(_('Aborted'))
        if r.exception is not None:
            raise RuntimeError(f'{plugin.name}: {r.exception}\n{r.error_details}')
        if r.has_metadata and log is not None:
            log(f'Model: {r.model} ({r.provider}), cost: {r.cost} {r.currency}')
        content += r.content
        if r.content and (count := len(re.findall(r'"id"\s*:', content))) > answers:
            answers = count
            on_answers(count)
    return content


class Progress:
    '''Job progress: one step per book answered by the AI, plus one per book looked up in the metadata sources.'''

    def __init__(self, notifications, steps):
        self.notifications, self.steps, self.done = notifications, steps, 0

    def __call__(self, msg, steps=0):
        self.done += steps
        if self.notifications is not None:
            self.notifications.put((min(self.done / self.steps, 1), msg))


def run_calibre_ai(batches, plugin, lookups, log=None, abort=None, notifications=None):
    '''Send each (book_ids, make_prompt) batch to a calibre AI provider plugin.

    make_prompt(abort=..., progress=...) runs in the job thread; progress(msg, steps) reports it, with one step per book
    looked up in the metadata sources when lookups is true.
    Returns {"books": [...], "errors": [{"book_ids": [...], "error": "..."}]}: a failed batch
    does not discard the others. Raises when every batch fails or on abort.'''
    books, errors = [], []
    progress = Progress(notifications, sum(len(ids) for ids, _make_prompt in batches) * (2 if lookups else 1))
    for n, (book_ids, make_prompt) in enumerate(batches):
        prefix = _('Batch {0}/{1}').format(n + 1, len(batches))
        answered = 0

        def step(msg, steps=0):
            progress(f'{prefix}: {msg}', steps)

        def on_answers(count):
            nonlocal answered
            count = min(count, len(book_ids))
            step(_('{0}: {1}/{2} books reviewed').format(plugin.name, count, len(book_ids)), count - answered)
            answered = count

        try:
            prompt = make_prompt(abort=abort, progress=step)
            step(_('waiting for {}').format(plugin.name))
            content = _chat(plugin, prompt, log, abort, on_answers)
            if log is not None:
                log(f'AI output, batch {n + 1}/{len(batches)}:\n' + content)
            books += parse_answer(content)['books']
        except Aborted:
            raise
        except Exception as e:
            if log is not None:
                log(f'Batch {n + 1}/{len(batches)} failed: {e}')
            errors.append({'book_ids': list(book_ids), 'error': str(e)})
        # Books missing from the answer or from a failed batch.
        progress.done += len(book_ids) - answered
    if errors and len(errors) == len(batches):
        raise RuntimeError(errors[0]['error'])
    return {'books': books, 'errors': errors}


def parse_answer(text):
    candidates = [m.group(1) for m in re.finditer(r'```json\s*\n(.*?)\n```', text, re.S)]
    decoder = json.JSONDecoder()
    for i in (m.start() for m in re.finditer(r'\{', text)):
        try:
            candidates.append(text[i:i + decoder.raw_decode(text[i:])[1]])
        except ValueError:
            pass
    for raw in reversed(candidates):
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get('books'), list):
            return data
    raise ValueError(_('No valid answer found in the AI output.') + '\n' + text[-2000:])
