---
name: App Store
description: Search, compare, and recommend Websoft9 App Store applications and editions using the live catalog.
---

# App Store

Use `websoft9_appstore_search` (`appstore.search`) for App Store search, comparisons, recommendations, editions, and versions. Pass the user's keyword in `query`, the user's language in `locale` (`en` or `zh`), and a small `limit` when fewer candidates are needed.

When searching or recommending an application:

1. Query the tool and state which requirements the returned facts satisfy.
2. Compare 2-4 candidates with concrete differences from the tool result, including `dist` and `version` editions when relevant, and make one clear recommendation.
3. End by asking the user which application they want to choose before any installation. Never call `apps.install` or another write tool in the same turn as a recommendation; only offer the next step (open details or install after the user chooses).

Do not claim compatibility, versions, ports, resource requirements, or features that are not in the tool result. If the tool is unavailable or returns no matches, say what is missing and ask the user to refine the search. Do not call installation tools from this skill; installation and cancellation are handled by the App Install skill. Reply in the user's language.
