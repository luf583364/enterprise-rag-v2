# Message Reading and Copy Design

## Goal and constraints

Improve long document-analysis answers without changing chat transport,
business semantics, permissions, SSE contracts, retry behavior, or continuity.
Both user questions and completed assistant answers need a local copy action;
editing and resume-from-breakpoint remain out of scope.

## Reading order and presentation

Plain assistant content is rendered through a safe, allowlisted Markdown
projection: section headings, paragraphs, ordered and unordered lists,
blockquotes, inline emphasis/code, rules, and existing result tables. Standalone
bold section labels such as `**【核心内容】**` are normalized into real headings.
No raw HTML, links, images, scripts, or `v-html` are accepted.

The assistant bubble keeps the existing surface but caps readable width at
960px. Body text uses the existing font tokens at 15px/1.78; sections use one
brand accent and separators rather than a card for every paragraph. Quotes are
reserved for direct source excerpts and receive a distinct blockquote style.
Tables keep their existing bounded scroller through `DynamicResultTable`.

## Copy behavior and states

Completed messages with non-empty source content expose one low-emphasis copy
button. It writes the original message text to the browser clipboard, so copied
answers retain Markdown for pasting into documents or other editors. The button
has idle, copied, and error states; status changes are announced through an
`aria-live` region. Streaming partial answers do not expose the action. No
server request, audit mutation, or conversation-state change is introduced.

## Responsive and accessibility acceptance

- Desktop 1440–1920px: assistant copy remains below the reading surface and
  lines do not exceed the 960px message width.
- At 720px and below: message width becomes 100%, type scales to 14px, and
  tables remain internally scrollable.
- Buttons are keyboard operable with visible focus and non-colour text states.
- Untrusted HTML is displayed as text; no executable DOM is created.
- Clipboard denial displays a retry state without changing message content.
