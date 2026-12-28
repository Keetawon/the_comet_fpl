# Connecting The Comet FPL Facebook Page

**Keep live delivery disabled.** The adapter and integration tests use synthetic
payloads. No access token, test post or Page read is required for development.
These instructions cover a Page controlled by the owner. Personal profiles,
groups, Instagram, Reels and browser automation are outside this integration.

The client pins **v27.0**. Meta's [Graph changelog](https://developers.facebook.com/docs/graph-api/changelog/)
lists v27.0 as the latest version reviewed on 27 December 2026. It also lists
v21.0 through v26.0 as available at that date. The worker refuses a different
configured version or a conflicting response version. Review the changelog,
permission references and test fixtures before upgrading.

## One-time setup by the owner

1. In [Meta for Developers](https://developers.facebook.com/apps/), create or
   select the business app for this Page. Add the use case for managing Page
   content and the login flow available to that app. Use a person who manages
   **The Comet FPL** and has a role on the app. Confirm Page tasks and choose
   only the scopes needed below. Meta distinguishes access for app roles from
   [Advanced Access](https://developers.facebook.com/docs/resp-plat-initiatives/individual-processes/data-handling-questions/faqs).
   Complete any required business verification and [App Review](https://developers.facebook.com/docs/resp-plat-initiatives/app-review/introduction/)
   in the app dashboard before production. A developer tool token alone cannot
   establish production access.
2. Use the [Graph API Explorer](https://developers.facebook.com/docs/graph-api/guides/explorer)
   with **your app** selected for read-only setup. Authorize the User token
   and query `GET /me/accounts?fields=id,name,tasks`. Check the exact numeric
   Page ID and assigned tasks. Confirm the app has only the intended Page
   selected. Do not run the sample publish requests in the getting-started guide.
3. Follow Meta's [long-lived token procedure](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived/)
   server-side. Exchange a valid short-lived User token with the app's ID and
   secret, then use the resulting long-lived User token on the
   [accounts edge](https://developers.facebook.com/docs/pages-api/getting-started/)
   to retrieve the **Page** access token. Check the granted scopes, granular
   Page selection and validity in Meta's [token debugger](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/debugging/).
   Discard temporary secrets safely. The social service does not need a
   Facebook password, User token, cookie or app secret. Access can be revoked
   even for a long-lived token.
4. Store `FACEBOOK_PAGE_ACCESS_TOKEN` in the private runtime's secret manager.
   Set `FACEBOOK_PAGE_ID` to the numeric ID from step 2 and
   `FACEBOOK_GRAPH_API_VERSION=v27.0`. Keep secrets out of Git, shell history,
   web assets, URLs and logs. Use separate credentials and data directories
   for each environment. The current client uses a Bearer header over HTTPS.
   If the app requires [app secret proof](https://developers.facebook.com/docs/graph-api/guides/secure-requests/),
   keep delivery disabled until the deployment supports that additional
   server-side requirement.
5. Verify permissions **read-only** with the following command from `social/`
   in a locked-down environment after injecting the secrets. The constructor
   below has no write guard, so it cannot submit a post.

   ```sh
   uv run --frozen python -c "import os; from comet_social.facebook import FacebookPublisher as FB; c=FB(os.environ['FACEBOOK_PAGE_ID'],os.environ['FACEBOOK_PAGE_ACCESS_TOKEN'],os.environ['FACEBOOK_GRAPH_API_VERSION']); print(c.validate_permissions())"
   ```

   Expect the correct Page ID and `can_post: True`. This capability check
   verifies the token's current Page context. It cannot enumerate the User's
   individual grants. Meta still checks each operation. Missing access, wrong
   Page or missing capability blocks writes. Verify Insights separately with
   an existing Page post in Explorer if available.
6. Keep the worker paused until **explicit approval to activate live delivery**.
   Use the project activation runbook and start with one reviewed real fixture.
   Check its post ID, images, Thai caption and audience in Business Suite.
   Only then consider unattended operation. Never publish a test to this Page.

## Operations and permissions

Use the operation-specific references for this version. The broad Pages quick
start covers additional products and some scope names differ across guides.

| Operation | Transport | Required evidence |
|---|---|---|
| `validate_connection`, `validate_permissions` | [GET /me](https://developers.facebook.com/docs/graph-api/reference/page/) with `id` and `can_post` | A Page token whose ID matches the configured Page. Meta's Page reference documents Page read requirements including `pages_read_engagement`, `pages_read_user_content`, `pages_show_list` and the `MODERATE` task. |
| `upload_photo`, `publish_single_photo` | [POST /{page-id}/photos](https://developers.facebook.com/docs/graph-api/reference/page/photos/) | `CREATE_CONTENT` task, Page token, `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`. Use multipart PNG, Thai caption and custom alt text. |
| `publish_multi_photo`, `schedule_post` | Stage unpublished photos, then [POST /{page-id}/feed](https://developers.facebook.com/docs/graph-api/reference/page/feed/) | Same publishing grants. Each ordered `attached_media` field refers to an uploaded photo. |
| `get_post_status` | [GET /{page-id}_{post-id}](https://developers.facebook.com/docs/graph-api/reference/page-post/) | Own Page token with Page read access. Validate the Page author, full post ID and publication flag. The adapter hashes the returned message for comparison. |
| `publish_comment` | [POST /{post-id}/comments](https://developers.facebook.com/docs/graph-api/reference/object/comments/) | Separate `MODERATE` task and `pages_manage_engagement`. Requires a published Page-owned parent post. No comment is scheduled by default. |
| `get_page_insights`, `get_post_insights` | [Page](https://developers.facebook.com/docs/graph-api/reference/insights/) and [post](https://developers.facebook.com/docs/graph-api/reference/post/insights) `GET /{id}/insights` | `ANALYZE` task, `read_insights`, `pages_read_engagement` on the Page token. Aggregate counts use Page read access and the [reactions](https://developers.facebook.com/docs/graph-api/reference/object/reactions), [comments](https://developers.facebook.com/docs/graph-api/reference/object/comments/) and Page post fields. |

### Publication constraints

- Single photos return **two IDs**. The photo ID is for media. Only the Page
  post ID can confirm the slot and link its engagement. The adapter returns
  the accepted ID immediately. Verify the actual permalink during readback.
- [Page Photos](https://developers.facebook.com/docs/graph-api/reference/page/photos/)
  specifies a 10 MB maximum and recommends smaller PNGs for quality. The app
  caps a feed post at ten images including the cover. This is a local limit.
  Albums are ordered multi-photo feed posts. Staged photos stay unpublished
  until the feed request succeeds. Unused uploads normally expire after
  roughly 24 hours.
- Matchday uses the worker's clock so it can check data, kickoff and the
  emergency stop immediately before delivery. Native `schedule_post` is a
  separate adapter capability. [Pages posts](https://developers.facebook.com/docs/pages-api/posts/)
  gives a 10-minute to 30-day interval, while the [Feed reference](https://developers.facebook.com/docs/graph-api/reference/page/feed/)
  lists 75 days as the upper bound. Use their stricter intersection.
  The adapter stages temporary photos and sends a UTC Unix timestamp with
  `published=false` and `unpublished_content_type=SCHEDULED`. An accepted
  native schedule would need to be managed in Meta even if this worker stops.

## Recovery

| Worker signal | Safe response |
|---|---|
| `wrong_page`, `token_invalid`, `permission_denied` | Pause delivery. Check the Page ID, app status, grants, task assignments and token validity. Rotate credentials, restart the private service and rerun the read-only check. |
| `rate_limited` | Wait for Meta's limit to clear. Retry only after a definite rejection and fresh eligibility checks. Never bypass daily or kickoff limits. |
| Failed album stage | Inspect the sanitized photo-ID receipt. No feed request follows an incomplete upload. Leave orphan uploads unpublished. Rebuild the whole set only if creation of a public post has been ruled out. |
| Timeout, malformed write response, 5xx, unknown receipt or unexpected API version | Treat delivery as ambiguous. Never automatically resend. Check Page posts and scheduled posts in Business Suite. Compare exact fixture group, media, time and caption, then use `get_post_status` to verify a candidate. Record the matching ID or leave the slot held. An empty or failed read is insufficient proof of non-publication. |
| No Insights or invalid metric | Keep the confirmed post. Check grants and the versioned catalogue. An unavailable value must remain null. |

## Measurement

`metrics.collect` accepts a publication instant to collect snapshots around
24, 72 and 168 hours of post age. It skips missed windows and records actual
capture time. A Page query uses `post_id=None` and runs at most once per UTC
date. Each response contributes aggregate counts or explicit missing reasons
in `social_metrics`. The matching `social_captures` row records its sanitized
digest. No commenter text, profiles, paging URLs or provider error bodies are
stored. Collection requests a bounded set of aggregate fields only.

Current candidate fields are media views, unique media viewers, reactions,
comments including replies where available, and shares. Meta's
[Insights catalogue](https://developers.facebook.com/docs/graph-api/reference/insights/)
describes a 100-like eligibility threshold for Page Insights, daily updates
for many metrics and version-specific deprecations. Check the actual Page.

Reconcile one real response with the equivalent Business Suite period and
definition **before** promoting its `verified_semantics` flag in
[`metrics.py`](../../social/comet_social/metrics.py). Until then only mock data
can produce the derived rate. For each eligible post use
`1000 × (reactions + comments + shares) / unique viewers`.
Require a positive denominator and complete counts. Report the median across
posts in the same six-hour age window, Page and API version. Keep late, missing
and simulated observations separate. Never sum lifetime snapshots or use
engagement as a football feature.
