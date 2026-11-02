---
name: react-atomic-design
description: Implement and test React UI in this repository, including VTEX Admin compatibility and extension account boundaries.
---

Keep shared primitives in packages/ui/src/atoms and behavior in feature modules. Extract molecules/organisms when composition warrants it, without empty layers. React is a peer dependency. Run the separate React 16 Admin preparation/typecheck after shared UI edits. Account changes remount state and discard delayed results. Render catalog/AI strings as text. Cover loading, errors, permissions, evidence review, export and account switching with Testing Library and Playwright.
