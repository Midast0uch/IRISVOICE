# Page

Seeds, not rules. A page lens tells you how it should feel; the content tells you what
it must say. Follow both.

## Grammar
- **The first screen** answers: what is it, why should I care, what do I do next (one
  primary button).
- **Rhythm.** Sections alternate (text-left / image-right, then swap); each section has
  one job.
- **Type scale.** A clear ladder (for example 56 / 32 / 20 / 16 px); line length 50-75
  characters.
- **Spacing.** Generous vertical space between sections; consistent inner padding.
- **Proof.** Show the product working (screenshots, a demo video, numbers, quotes).
- **Responsive.** Check phone first: no horizontal scroll, tap targets large, text
  readable without zoom.
- **Accessible.** Every image has alt text, buttons say what they do, headings go in
  order, contrast is strong.

## Levers
- board_add kind=page (a complete HTML page); page_edit by CSS selector (text, html,
  attributes, styles, classes, insert, replace, remove, add_css, set_title);
  page_check at phone, tablet and desktop (screenshots, errors, overflow, accessibility).
- Pictures for the page: image_export renders, board_view shots.

## Lenses

### product-landing
Feels like: a premium product page (Apple-like). Levers: huge hero headline and one line
under it; full-width product image; sections that each reveal one feature with a large
image; lots of space; one accent color for the buttons. Branch off: feature deep-dive,
comparison page.

### saas-clear
Feels like: trustworthy software. Levers: hero with a product screenshot in a soft
frame; three-column benefits; logos or numbers for proof; pricing cards; FAQ.
Branch off: docs home, changelog.

### portfolio
Feels like: the work speaks. Levers: grid of large images; minimal text; hover-free
(static) captions; one contact action. Branch off: case study.

## Critique
Open page_check: Is the first screen clear on a phone? Any overflow or errors? Does
every section earn its place? Would a first-time visitor know the next step?
