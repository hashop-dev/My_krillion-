# Network Behaviour

## Observed during page loads

A controlled page-load capture recorded a successful GET /api/today (200) and GET /api/announcements/current (200) from https://krillion.io. The page loaded first-party Next.js assets and generated a large number of third-party advertising and analytics requests. The initial capture contained 132 network transactions and was incomplete because some responses were still pending and event-allocation limits were reached.

## Observed during the approved answer replay

A fresh anonymous Chromium session repeated one answer through the UI. REA recorded the first-party POST /api/submit with status 200. Request and response bodies were deliberately disabled in this replay. The visible UI displayed the answer's tier and score after the response.

## First-party API paths found in client code

The following entries are static client-code references; only the routes marked observed above were confirmed in network traffic.

| Route | Evidence | What can be said |
|---|---|---|
| GET /api/today | Observed, 200; also referenced in client code | Loads the current daily puzzle state. The complete response was not analyzed or reproduced in these reports. |
| POST /api/submit | Observed, 200; static payload builder inspected | Client sends date, prompt ID, answer, player ID, run ID, and a preview-correction flag. The UI uses the JSON result to render feedback. |
| POST /api/today/complete | Static client reference only | Completion code sends date, player ID, score, record state, run ID, and submission receipts. |
| /api/announcements/current | Observed GET, 200 | Supplies announcement state. |
| /api/feedback, /api/suggest, /api/announcements/vote | Static references only | Feedback, prompt suggestions, and announcement voting flows exist in client code. |
| /api/packs/*, /api/party/*, /api/account/*, /api/restore, /api/unlock | Static references only | Additional modes, party, progress, purchase, and unlock flows are referenced. Their server behavior was not tested. |

The client code suggests that a submission receipt is used when completing a daily run. That is evidence of a client/server completion protocol, not proof of the server's exact anti-cheat guarantees. No request bodies, authentication tokens, answer-bank payloads, or complete puzzle responses were saved in these reports.

## Limitations and implications

- Network capture was noisy due to ad-tech and analytics traffic. The larger replay recorded 673 requests and 28 failures across all origins; those failures are not evidence that a first-party game endpoint failed.
- Capture limits and pending requests make this an incomplete traffic inventory. Client-code paths do not prove a route is reachable or describe its server implementation.
- The public page returned Vercel/Next.js-related response headers. This supports, but does not prove, the deployment inference in FRONTEND_ARCHITECTURE.md.
- Rocket should keep scoring and answer validation server-side, use idempotent submission receipts, and reject client-supplied scores. Keep gameplay endpoints separate from analytics and advertising integrations.

