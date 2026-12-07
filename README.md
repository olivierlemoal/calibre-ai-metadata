# AI metadata

A calibre plugin that asks the AI provider configured in calibre to rework the metadata and tags of the selected books, then shows the proposal in calibre's side-by-side review dialog before anything is saved.

It reviews title, title sort, authors, author sort, tags, series, publisher, publication date, languages and identifiers. Unlike calibre's *Download metadata*, it tags books with your own vocabulary (the prompt includes your existing tags, series and authors), cleans up titles and names, and flags the values it cannot back up.

## Requirements

- calibre 9.0 or later
- An AI provider configured in calibre (OpenRouter, OpenAI, Anthropic, Google, Ollama, LM Studio…). The plugin reuses calibre's AI settings, the same ones as calibre's built-in AI features.

## Installation

Download `ai_metadata.zip` from the [latest release](https://github.com/olivierlemoal/calibre-ai-metadata/releases/latest), then in calibre: *Preferences → Plugins → Load plugin from file*, and restart calibre.

## Usage

Select books, then click **AI metadata** in the toolbar. The AI works in the background; the Jobs panel shows its progress. When it is done, review each book: proposed values on the left (editable), current values on the right. Nothing is written until you accept.

![Review dialog: proposed metadata on the left, current metadata on the right, the AI notes on top, and two flagged fields](docs/review.png)

### Flagged values

The AI states where each proposed value comes from, and the plugin checks it. Facts about the edition (title, authors, series, publisher, date, identifiers) are flagged next to their label when they need a look:

| Flag | Meaning |
|---|---|
| *from the AI's memory* | The AI knows the value but did not read it anywhere. Also used for a "web search" when web searches are disabled for the AI provider. |
| *not found in the book text* | The AI says it read the value in the book text sent to it, but it is not there. |
| *not found in the catalog records* | Same, for the records of calibre's metadata sources. |
| *not found in the current metadata* | Same, for the book's current metadata and description. |
| *no source given* | The AI did not say where the value comes from. |

**Accept all** asks for confirmation when the books you have not seen yet contain flagged values.

### Good to know

- Tags, series and publishers that differ from existing ones only by case are mapped to the existing spelling, so a proposal never renames an item library-wide.
- New tags follow the language of your existing tags, or calibre's interface language if the library has none. The AI notes follow calibre's "respond in the interface language" setting.
- Books are sent in batches of 10, or 5 with the options below. If a batch fails, the others are still reviewed and the books the AI could not handle are listed.

## Settings

*Preferences → Plugins → AI metadata → Customize plugin*, or the arrow next to the toolbar button.

![Settings dialog: AI instructions and the two options that give the AI more information](docs/settings.png)

- **Instructions for the AI**: tagging and naming conventions. Edit them to match your library.
- **More information for the AI (slower)**, both off by default. They help the AI identify your edition (publisher, date, ISBN):
  - **Send the title and copyright pages**: the first ~4000 and last ~1500 characters of the EPUB, KEPUB, AZW3 or PDF file. More tokens. Files with DRM or without a text layer are sent without it.
  - **Look up calibre's metadata sources**: looks each book up in the sources enabled in *Preferences → Metadata download* (Google Books, Amazon…), like *Download metadata*, and gives the 3 best records to the AI, which picks the one matching your edition. Up to about 30 seconds per book, 3 books at a time.
- **AI provider**: calibre's own AI configuration, shared with calibre's other AI features.

## Privacy

Each run sends the metadata of the selected books (title, authors, description, tags…) plus your library's tag, series and author names to the configured AI provider. With the title and copyright pages option, the start and end of each book's text are sent too. With the metadata sources option, the title, authors and identifiers of each book are sent to those sources, as with calibre's *Download metadata*.

## Development

```sh
./build.sh                     # build ai_metadata.zip
./build.sh --install           # build and install it into calibre
calibre-debug -e tests/run.py  # run the tests against the source tree
```

The build extracts translatable strings into `translations/messages.pot`, compiles the `.po` catalogs and packages the plugin. Translations: copy `translations/messages.pot` to `translations/<lang>.po` and translate it.

Releases: bump `version` in `__init__.py` and push to `main`. CI runs the tests, then publishes `v<version>` with the zip attached when no release exists for that version yet.

## License

GPL-3.0
