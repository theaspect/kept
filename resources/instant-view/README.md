# Instant View templates

Telegram builds an Instant View (the full article inside Telegram) only for sites that have a template. For a site
without one, we write our own on Telegram's platform and use it through its `rhash` (D098). Each template here is
the text pasted into Telegram's editor; the editor keeps the real copy, tied to the Telegram account that made it.

| Site | Template | rhash | Checked |
| --- | --- | --- | --- |
| threadreaderapp.com | [threadreaderapp.com.txt](threadreaderapp.com.txt) | `18b43263d5276e` | in the editor, 2026-12-16: text, pictures, a video and a quoted post; through a TDLib session, 2026-12-16: the full page (paragraphs, photos, videos, the quote); in kept: the mirror "Thread Reader Instant View" |

## How a template is used

A link of the form `https://t.me/iv?url=<the page, URL-encoded>&rhash=<the template's hash>` opens the page as an
Instant View built with that template, for anyone, without Telegram's approval (instantview.telegram.org: "the rhash
parameter in the link determines which template is used to create the page"). Approval is only for making the
template apply to every link of the site for every user; kept does not need it. In kept a template is a mirror rule
whose mirror is that link (`src/kept/core/settings.py`, "Thread Reader Instant View"): the link capture asks
Telegram for its preview and its Instant View and keeps them like any mirror's, in a tab of their own (D098).

## Making or changing one

1. Open https://instantview.telegram.org/my and log in: your phone number, then a confirmation in the Telegram app.
2. Paste an address of the site into the box and press Enter: the editor opens with the page (left), the rules
   (middle) and the Instant View (right).
3. Paste the template from this folder into the rules, replacing what is there. The editor saves as you type
   ("Saved"). Errors and warnings show at the bottom.
4. Check the Instant View on several pages of different kinds (text only, pictures, video, embeds). Telegram's
   [checklist](https://instantview.telegram.org/checklist) says 10 to 15 before relying on it; **Track Changes**
   records the pages you open and tells you when one stops working.
5. **VIEW IN TELEGRAM** (top right) is the `t.me/iv` link with the `rhash`: copy its address. Keep the `rhash` in the
   table above. Publishing, "Mark as checked" and submitting are for Telegram's review, not needed here.
6. Commit the template here. The `rhash` stays the same through edits (checked 2026-12-16: the Thread Reader
   template kept `18b43263d5276e` through a dozen of them), so a page asked for again gets the template as it is now;
   kept keeps the earlier copies.

## The language, and what tripped us up

The rules language is documented at https://instantview.telegram.org/docs (XPath 1.0 with a few additions such as
`has-class()`). What the Thread Reader template ran into:

- **`NESTED_ELEMENT_NOT_SUPPORTED`**: a picture (`<figure>`), a video or a `<blockquote>` inside a paragraph. A
  paragraph holds text only: move media and quotes out of it (`@after_el`), then make the paragraph.
- **`INVALID_FUNCTION`**: `@after_el` and `@before_el` take their base as a quoted XPath, `@after_el("./..")`, or a
  variable; quotes inside it are single quotes.
- **`SUBPAGE_GET_ERROR`** with "Can't fetch resource" at the bottom: Telegram's bot could not fetch a picture. With
  many pictures it is usually the picture host throttling the burst: **Reload** (what was fetched is kept). One
  picture that cannot be fetched at all means no Instant View for the whole page: the language has no "skip a
  missing picture".
- **Properties take their first value**: set `description` and `image_url` after the cleanup that gives them their
  text, or they keep an earlier, rougher one.
- **Lazy pictures**: many sites put a placeholder in `src` and the real address in `data-src`:
  `@set_attr(src, @data-src): ...`.
- **The link preview**: `description` and `image_url` decide it. Not the page's meta image when it is a screenshot of
  the text (it gets read again by OCR for nothing): the first real picture, and the first paragraph's own words.
  When `image_url` matches nothing, Telegram takes the page's meta image anyway: give a second `image_url` line as
  the fallback (a property keeps its first value, so the later line only counts when the earlier one is empty).
- **No small pictures**: an `<img>` inside a paragraph is refused (`NESTED_ELEMENT_NOT_SUPPORTED`), and a `<figure>`
  is drawn at the full width whatever its `width` and `height`, so an avatar or an icon comes out large.
- **`NO_MEDIA_FOUND`**: a picture in the article that cannot be fetched (404) leaves the whole page without an
  Instant View. Avatars are the usual culprit: a page keeps the address it had, and the address dies when the person
  changes their picture. Keep avatars out of the article.
- **`(//path)[1]`** takes the first match on the whole page; `//path[1]` takes the first in each parent, which on a
  page with many cards is one per card.
