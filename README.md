# Gregg Shorthand Dictionary — searchable

A static site for searching the 1930 Anniversary Edition of the *Gregg Shorthand
Dictionary* (John Robert Gregg; shorthand plates by Winifred Kenna Richmond).
Type a word and the site shows the scanned page with the word highlighted. The
shorthand outline is printed right after the word.

The scan (`gregg-shorthand-dictionary.pdf`) is the
[`gsd.pdf`](https://greggshorthand.github.io/gsd.pdf) hosted at
[greggshorthand.github.io](https://greggshorthand.github.io/), which also has
the Anniversary Manual and many other Gregg Shorthand books.

The site is in `docs/`, ready for GitHub Pages: *Settings → Pages → Deploy from a
branch → `main` / `/docs`*.

## How it is built

`scripts/build.py` does everything; each step skips output that already exists.

1. **Split**: renders PDF pages 13–272 (printed pages 1–260) to
   `work/ocr/page-NNN.png` (300 dpi, used for OCR) and
   `docs/pages/page-NNN.png` (200 dpi, 16-level gray, about 55 KB each, used by the site).
2. **OCR**: runs Tesseract twice per page (`--psm 4` and `--psm 11`), because each
   mode misses different words where shorthand strokes touch the type.
3. **Index**: merges both passes and drops shorthand strokes misread as text
   (non-words, low confidence). Two-letter tokens are kept only if they are
   real words read with high confidence and line up with the entry column
   (this is how *go*, *by*, *of*, *on*, *or* and *up* are found). Words that sit
   almost touching on one line are joined, because OCR splits two-word entries
   (*watch tower*, *terra cotta*) and words crossed by a stroke (*nitroglyc|erin*);
   pairs printed with a comma (*bill, built*) stay separate. It then cross-checks against
   the scan's own 2010 Acrobat OCR layer, if `/usr/share/dict/words` is present:
   that layer fixes our misreads where it has a real English word in the same
   spot, and adds real words we missed. The result goes to `docs/index.json`:

   ```json
   {"pages": [1, 260], "pageImage": "pages/page-{n}.png", "aspect": 0.72,
    "words": {"abhorrence": [[1, 0.384, 0.5248, 0.1233, 0.025]], ...}}
   ```

   Each match is `[printed page, x, y, width, height]`, with the box given as a
   fraction of the page size.

4. **Static pages for search engines** (`scripts/static_pages.py`): generates
   `docs/p/N/` for each page, with the scan, its words as text linking to the
   search, and prev/next links. It also writes `docs/sitemap.xml`, the
   "Browse all pages" list in `docs/index.html`, and `docs/og.png` (social
   preview image). It reads only `docs/index.json`, so you can re-run it on
   its own.

Requirements: `poppler-utils`, `tesseract-ocr` (eng), Python 3 with Pillow.

```sh
python3 scripts/build.py          # about 3 minutes on 8 cores
cd docs && python3 -m http.server # then open http://localhost:8000
```

To rebuild from scratch, delete `work/` and `docs/pages/`.

## Search page

- Prefix suggestions as you type. Case, accents, spaces and hyphens are ignored
  (`zoology` finds `zoölogy`, `watchtower` finds `watch tower`).
- Words found more than once show a button for each page.
- If OCR missed a word, the site shows the page where the word would fall
  alphabetically.
- **Quiz** (or `Space`): hides one of the 3,000 most common English words in the
  dictionary on its page so you can read the outline; press again to reveal
  it. The list comes from `data/common-words.txt` (top 10,000 English words from
  [wordfreq](https://github.com/rspeer/wordfreq), CC BY-SA 4.0) and is stored
  as `quiz` in `docs/index.json`.
- Links can be shared: `#q=abolition`, `#p=42`. `?q=abolition` works too, so
  another site can add a search box with a plain HTML form:

  ```html
  <form action="https://stefansiegert.net/gregg-shorthand-dictionary/">
    <input name="q" placeholder="Look up a word"> <button>Search</button>
  </form>
  ```
 Keys: typing anywhere starts a search, `←` `→` turn pages, `Space` quiz.

Known limits: OCR misses some entries whose type is overlapped by a shorthand
stroke (for example *abandonment* on page 1), and some indexed words are
truncated misreadings.

## Copyright

- **United States: public domain.** Works published in 1930 entered the US public
  domain on 1 January 2026, at the end of the 95-year term, whether or not the
  copyright was renewed. The earlier 1901 and 1916 copyrights named in the book
  expired long ago.
- **Elsewhere:** John Robert Gregg died in 1948, so his text is public domain in
  life + 70 countries (since 2019). The shorthand plates' writer, Winifred Kenna
  Richmond, has no death date on record that I could find. If the plates count
  as her personal authorship and not work for hire for the Gregg Publishing
  Company, their status outside the US can't be confirmed.
- The scan itself is a faithful reproduction of a public-domain book and gets
  no new copyright in the US.

## License

The code (`scripts/`, `docs/index.html`) is released under the [MIT License](LICENSE).
The book scan, the page images and the OCR word index are taken from a
public-domain work and are not covered by that license.
