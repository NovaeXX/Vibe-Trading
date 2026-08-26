# Auction Scroll Unification Design

## Goal

Remove duplicated simulation messaging and make every auction-board result view use the same mobile scroll-collapse behavior, including gestures that begin above the stock list.

## Interaction

- Remove the post-market simulation disclaimer under the page title.
- Remove the post-market simulated-holdings metric from the heading.
- Review, observation, formal, and trade-history views report their active list scroll offset to the page.
- A vertical touch gesture beginning in non-list page content forwards movement to the active list viewport.
- Native list scrolling remains unchanged when a gesture begins inside the active viewport.
- Use an 8 px threshold and require vertical movement to exceed horizontal movement.
- Once the active list offset exceeds 8 px, the existing compact state hides nonessential page chrome.

## Boundaries

- Frontend only. No API, database, strategy, or trade-lifecycle changes.
- Preserve virtualized ranking rendering.
- Preserve buttons, tabs, inputs, and stock-detail interactions.

## Verification

- Component tests assert removed copy and metric.
- Component tests assert trade-history scrolling updates the shared compact state.
- Browser tests at 390x844 assert a drag beginning in the heading scrolls review and trade-history lists.

