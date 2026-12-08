# Page

Seeds, not rules. A page is read in a scroll, on any screen, by anyone. Each dimension
below is a part of that experience, with the levers that shape it. A lens tells you how it
should feel; the content tells you what it must say.

## Grammar

### message
What the visitor must understand and do.
- The first screen answers three questions: what is it, why should I care, what do I do.
  Levers: page_edit set_text on the hero h1 / subline; one primary button (add_class for
  the primary style); page_check desktop + phone screenshots of the first screen.
- One page, one goal: every section moves the visitor toward it.
  Levers: remove sections that do not (page_edit remove); repeat the call to action at the
  end.

### structure
The order of the story.
- Hero -> problem or promise -> proof (product working) -> details -> trust -> action.
  Levers: insert sections in order (page_edit insert before/after); headings h1 -> h2 -> h3.
- Each section has one job and one headline.
  Levers: one h2 per section; split sections that carry two ideas.

### layout-and-rhythm
How the eye moves down the page.
- Alternate: text left / image right, then swap; full-width moments between.
  Levers: add_css grid or flex rules; set_style on sections; full-width images.
- Generous vertical space between sections; consistent padding inside them.
  Levers: add_css section { padding: 96px 24px } and similar rules.
- Line length 50-75 characters for reading text.
  Levers: max-width on text blocks (set_style / add_css).

### type
- A clear scale (for example 56 / 32 / 20 / 16 px) and two weights.
  Levers: add_css for h1, h2, p; set_style for exceptions.
- Readable body text: 16-18 px, line-height 1.5-1.7.

### visuals
- Show the product working: screenshots, short loops, real numbers.
  Levers: image_export renders, board_view pictures (as data URLs or files), page plates
  embedding pictures; insert figure blocks.
- One visual language: same corner radius, shadows and spacing on every image.
  Levers: add_css img { border-radius; box-shadow }.

### color-and-brand
- Base, text, one accent for actions; contrast strong enough to read.
  Levers: add_css with CSS variables (:root { --accent }), set_style.

### responsive
- Phone first: nothing wider than the screen, tap targets 44 px+, text readable without
  zoom.
  Levers: page_check phone/tablet/desktop (overflow, screenshots); add_css media queries.

### accessible
- Every image has alt text, buttons say what they do, headings go in order, contrast is
  strong, the page has a lang and a title.
  Levers: page_check accessibility list; set_attr alt / aria-label; set_title; set_attr on
  html lang.

## Toolbox
board_add kind=page (a complete HTML page), page_edit (set_text, set_html, set_attr,
remove_attr, set_style, add_class, remove_class, insert, replace, remove, add_css,
set_title; by CSS selector, index for one match, many edits in one call), page_check
(phone, tablet, desktop: screenshots, errors, overflow, accessibility). Pictures for the
page: image_export, board_view. Film the page for a video: board_film inside/fill on it.

## Lenses

### product-landing
Feels like: a premium product page (Apple-like).
Pushes: message (one big promise), visuals (huge product images), layout (lots of space).
Levers: huge hero headline + one line; full-width product image; one feature per section
with a large image; one accent color on buttons.
Branch off: feature deep-dive, comparison page.

### saas-clear
Feels like: trustworthy software.
Pushes: structure (benefits, proof, pricing), visuals (framed screenshots).
Levers: hero with a framed product screenshot; three-column benefits; numbers or logos as
proof; pricing cards; FAQ.
Branch off: docs home, changelog.

### portfolio
Feels like: the work speaks.
Pushes: visuals (large grid), restraint in text.
Levers: a grid of large images; minimal captions; one contact action.
Branch off: case study.

## Critique
Open page_check: Is the first screen clear on a phone? Any overflow or errors? Does every
section earn its place? Would a first-time visitor know the next step? Is the
accessibility list empty?
