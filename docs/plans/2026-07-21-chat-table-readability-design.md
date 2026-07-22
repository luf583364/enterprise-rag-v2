# Chat table readability design

## Goal and confirmed constraints

Knowledge and business answers may contain long, multi-column tables inside an
assistant message. Every cell value must remain visible by default; truncation
with ellipses is not allowed. When the table is wider than the message, only the
table region may scroll horizontally and the scrollbar must be available below
the final row. No API, SSE, citation, or business-data contract changes are in
scope.

## Layout and component behavior

`DynamicResultTable` remains the single reusable renderer. The card header and
cells use normal/preformatted wrapping plus `overflow-wrap: anywhere`, so both
Chinese prose and long unbroken identifiers remain readable. Columns keep a
bounded minimum and maximum width: short tables fill the available message
width, while dense tables grow to their intrinsic width and overflow inside
`.result-table__scroll`.

The scroll container uses native `overflow-x: auto`, a stable bottom gutter,
and an explicit high-contrast scrollbar track/thumb. Native scrolling is
preferred over a custom range input because it preserves mouse, touchpad,
touch, Shift+wheel, and keyboard behavior without a second synchronized state.
The container is focusable and has an accessible label explaining that more
columns can be reached horizontally. The outer message/card never becomes the
horizontal scrolling surface.

## Responsive and accessibility acceptance

- Desktop widths (1440/1680/1920): all cell text wraps; no ellipsis remains;
  wide tables expose a bottom horizontal scrollbar.
- Narrow viewports: column bounds reduce, but values remain complete and the
  table continues to scroll inside the message.
- Keyboard: the scroll region can receive focus and arrow keys can move it.
- Focus uses the existing global `:focus-visible` token treatment.
- Header association stays semantic through the existing native table markup.
- Progressive-row animation and reduced-motion behavior remain unchanged.
- Empty, loading/progressive, and populated states keep their existing data
  semantics.

## Alternatives rejected

1. Expanding the whole message/page width would damage the chat layout.
2. Tooltips or click-to-expand cells would keep important content hidden by
   default.
3. A custom slider would duplicate native scrolling state and add avoidable
   keyboard and screen-reader risk.
