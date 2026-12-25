---
name: design-system
description: The design system for the user's projects (DESIGN.md with colours, type, spacing, components, light and dark theme, English / Russian / Hebrew). Use when a new site, page, dashboard or app interface is started, when UI of a project is added or restyled, or when the user speaks of the design system, DESIGN.md, theme, colours or fonts of a project.
---

# design-system: one look for all projects

Files next to this one:
- `DESIGN.md`: the rules and the binding values, in the open DESIGN.md format (version alpha). Read it before any UI work.
- `tokens.css`: the values as CSS custom properties, both themes.
- `components.css`: the components as plain classes; needs `tokens.css`.
- `example.html`: a whole page made of them, to look at and to compare with.

## Which design counts
1. The project has a `DESIGN.md` (root or `docs/`): it wins. Follow it; do not mix this one in.
2. The project has a look of its own but no `DESIGN.md`: keep the look, and offer to write it down.
3. A new project: use this one, unless the user asks for another look.

## Start a project with it
1. Copy `DESIGN.md` to the root of the project, and `tokens.css` and `components.css` to its styles folder. A copy, not a link: a later change here must not repaint finished projects.
2. Agree with the user on the accent colour if the project needs a face of its own. Change it in the copy, in `DESIGN.md` and `tokens.css` together, in both themes, and check the contrast.
3. Put the fonts into the project (see Typography in `DESIGN.md`).
4. With Tailwind v4, load `tokens.css` and use the variables directly: `bg-(--color-surface)`, `text-(--color-text-muted)`. With a component library, set its theme from the tokens instead of adding a second set of colours.
5. Mention `DESIGN.md` in "Agent notes" of `PROJECT_CONTEXT.md`.

## Work with it
- Take a component from `components.css` before writing one. A new one uses tokens only and gets a line in the project's `DESIGN.md`.
- A missing value is added as a token first, then used.
- Before the review, go through the list "Before it is done" in `DESIGN.md` and look at the page itself, not only at the code.
- Optional check of the format: `npx -y @google/design.md@0.4.0 lint DESIGN.md` (needs the network; warnings on `motion` and on unused colours are expected).
