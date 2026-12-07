---
name: finn-torget
description: Search FINN Torget, inspect sellers, manage account listings and saved searches, and read or send messages through native MCP tools.
---

# FINN Torget

Use the typed FINN Torget MCP tools and their structured results. Do not run the plugin's Python modules as command-line programs. This plugin supports Torget listings, not other FINN marketplaces.

## Parameter and result contracts

Use the published input and output schemas. Listing IDs are positive numeric strings. Conversation IDs are opaque strings containing ASCII letters, digits, hyphens, and underscores; pass them unchanged. Numeric limits, prices, status filters, and selected fields are validated before network requests. Invalid limits are rejected rather than silently adjusted. Omitted or null update fields leave existing values unchanged; a supplied description replaces the entire description.

Tools publish structured result schemas. Field-selected listing responses omit unrequested fields rather than filling them with nulls. Preserve the distinction between missing data, false, zero, and an unconfirmed write outcome.

## Authentication and authorization

Public search is available without login. Account operations use the existing Safari login through a local cookie service. If authentication is required, ask the user to sign in to FINN in Safari. Never expose cookies, authorization headers, write tokens, or raw authenticated requests.

Read and draft within the user's requested scope. Create, edit, publish, or delete listings, change photos or saved searches, and send messages only when the user explicitly requests the specific action. A request to implement or test a capability does not authorize changes to live account data.

Paid promotions, paid packages, seller-paid shipping, and paid upgrades are unsupported. Publishing supports free Standard only. The tools do not change delivery settings.

## Public search and categories

Use `search_listings` for public listings, `search_categories` for literal category or category-path matches, and `list_categories` for paginated category browsing.

- `for_rent` omitted or null searches all listings; true selects rentals and false selects items for sale.
- For private sales only, use `search_listings(seller_type="private")`. Skip separate seller checks for filtered results. Keep the filter across pages. Saved searches use their saved filters.
- `location` accepts dotted numeric FINN codes, not place names. Oslo is `0.20061`. Use verified codes for other locations rather than guessing.
- Start with `page=1, page_offset=0`. Continue with both `next_page` and `next_page_offset`, keeping filters unchanged. A result limit can leave the continuation on the same API page.
- `total` is the query-wide match count, not the number returned on one page. Null means no reliable total was supplied. FINN may limit accessible pages below that total; report this coverage limit.
- `has_more=null` means continuation could not be established from the API metadata.
- `published_after` accepts an ISO-8601 date or timestamp and filters public results strictly newer than that instant. A date such as `2026-11-01` means midnight UTC; timestamps must include a timezone. It works with direct searches and with `saved_search_id`; running a saved search requires FINN authentication. Continue using the returned page and offset, keeping the same cutoff. `scanned` counts upstream records examined on that page; records without a parseable timestamp are excluded when a cutoff is active.

Use `include_details` on `search_listings` to select `description`, `key_info`, or `images` for the returned page. Detail reads run separately, so cost grows with the number of returned listings. A failed detail read leaves the search result in place with `details_error`. Use `get_public_listing` or `get_public_listings_many` when you already know the IDs or need details for only a subset of results. Public detail reads do not require login.

## Owner listings and field selection

Use `list_listings` for the signed-in user's inventory. When IDs are known, use `get_listing` for one or `get_listings_many` for several rather than searching again. FINN listing IDs are strings.

`list_listings`, `search_listings`, `get_listings_many`, and `search_listings_fulltext` return ID and title by default. Request additional supported fields through `include_fields`, such as `["description"]` for owner details or `["*"]` for all fields available to that operation. `*` must stand alone. Unsupported fields, duplicates, and explicitly empty selections are rejected. Field selection does not change search matching or coverage.

`get_listing` can supplement owner details with rental metadata from an exact public-search match. Set `include_search_metadata=false` when only owner contents or status are needed. Do not infer rental status from `trade_type=SELL`: this value can also occur on rentals. Treat `for_rent` as established only when `rental_status_verified=true`; null means unknown. Public search does not establish owner publication status.

State whether information came from public search, the signed-in owner view, or the seller profile.

## Fulltext search of owner listings

Use `search_listings_fulltext` to match owner listing titles and descriptions. This retrieves each selected listing's details, up to four concurrently, rather than performing an upstream fulltext query.

- `status_facet` is an array of unique `ACTIVE`, `DRAFT`, and/or `DISPOSED` values; it defaults to `["ACTIVE"]`. Multiple statuses mean OR. `ALL` is unsupported here, although `list_listings` accepts `status_facet="ALL"`.
- `scan_limit` caps detail retrievals at 1–500 across all selected statuses. `limit` caps returned matches at 1–100 without reducing scan cost. No listing is retrieved twice within one search.
- Whitespace and uppercase `AND` mean conjunction; uppercase `OR`, quoted phrases, leading `-` exclusions, and parentheses are supported. Precedence is exclusion, AND, OR. Lowercase operators are literal words.
- Matching uses case-insensitive substrings, without stemming, regex, or wildcards. Terms may match across fields; a phrase must match within one field. Inside quotes, backslash escapes quotes and backslashes.
- Query limits are 8192 characters, 512 tokens, and 32 nesting levels. Invalid expressions fail before network requests.
- Request `include_fields=["snippets"]` for excerpts or `["description"]` for full descriptions. Field selection does not affect matching.

Report the statuses searched and the number scanned against `total_available`. `complete=false` means the search is incomplete; `has_more_matches` separately indicates truncated matches. Preserve successful results after partial failures. Retrieve only failed owner IDs with `get_listings_many`, evaluate the recovered text against the original query, and report any remaining failures or coverage limits. Recovering failed reads does not automatically make the original search complete.

## Seller profiles

Use `get_listing_seller(listing_id)` for visible seller information and to check the contact method before proposing a message. Seller `type` can be `private` or `professional`. The `contact_method` field is `finn_message` or `email` when known, and is omitted otherwise. It does not include an email address. This tool does not send a message or create a conversation.

The `seller` object contains `name`, `profile_url`, `type`, `member_since`, `identity_verified`, `rating_score`, and `rating_count`. Missing or malformed fields are null; false verification and zero ratings remain distinct from missing values. Unknown seller types are null, and anonymous profiles omit the profile URL. Present ratings and verification as FINN's reported information, not an independent endorsement.

## Creating and updating listings

Use `get_listing_options` for supported category and condition choices. Creation requires a non-null `creation_category_id` from category metadata; top-level search categories cannot be used to create listings.

Use `create_listing`, `update_listing`, or `update_listings_many` for the requested changes. Supply agreed prices and terms. Omit optional prices or discounts that the user has not supplied or approved. For rental ads, make the rental purpose and price period explicit; do not promise that FINN moderation will convert the listing into a particular rental format.

Condition is optional. Map the user's description to a supported label, or omit it when unknown. Do not infer a condition grade from functionality or assume that rental equipment has a particular wear level. Use labels returned by `get_listing_options`, such as `Pent brukt`, rather than unsupported labels such as `Brukt`.

Creation preserves the address supplied by FINN in the draft and verifies it during readback. It does not use a fixed default location. If the draft location is missing or invalid, supply a verified location through MCP and resume with the same draft ID; do not invent a location or create a replacement draft.

After failed creation, inspect any returned listing ID. Reuse a confirmed draft with `create_listing(draft_id=...)` rather than creating another listing to correct it.

Report `content_verified`, `submission_confirmed`, and `publication_status` separately. A submission receipt confirms receipt by FINN, not public visibility. Use owner state by listing ID to check publication; an editable form can still say `edit` or `draft` after submission. `list_listings` normalizes status filters to uppercase.

`Til kontroll` means FINN is reviewing the submitted listing. Do not republish it or use the Safari UI to advance moderation. If the user requires a replacement to be publicly visible before deleting the old listing, wait for owner status `Aktiv`. If status is unknown, report it as unknown and do not repeat submission to resolve the uncertainty.

## Photos

Use the current image list from `get_listing` to choose positions. Image positions are one-based.

- Append local images with `update_listing(image_paths=[...])`.
- Reorder, remove, or rotate existing images with `move_image`, `remove_image`, and `rotate_image`.
- Download an owner's original image with `download_image(listing_id, image_index, output_path)`. The destination directory must exist; existing files are not overwritten. Reuse a previous download only when its listing ID and image URI still match.
- For public ads, read the ordered `images` field with `get_public_listing` or request it with `get_public_listings_many`. Use `download_public_image(listing_id, image_index, output_path)` to download an original image without login. The destination directory must exist, and existing files are never overwritten.

An out-of-range index or existing destination does not indicate a broken download service. On retrieval failure, inspect the current image URI before retrying. After an uncertain upload, compare the listing's image list with expected and uploaded references before considering another attempt; repeating an upload can duplicate photos.

## Saved searches

Use `saved_searches` to read saved searches and their IDs, query text, and recognized filters. The `filters` object exposes known criteria and omits internal IDs and unknown opaque fields. Use `create_saved_search` to create one, `update_saved_search(search_id, query=..., name=..., product_category_ids=..., sub_category_ids=..., notifications=[...])` to update one, or `delete_saved_search(search_id)` to permanently delete one exact search. Deletion uses FINN's saved-search resource endpoint and verifies that a fresh read by the same ID no longer returns the search. Omitted fields and existing filters are preserved during updates. Query changes are supported for Torget searches. Use `product_category_ids` for results returned by category search with `kind=product_category`, such as `2.69.3962.255` for Langrenn; use `sub_category_ids` for a parent category such as `1.69.3962` for Skisport. Do not pass a product category ID through `category_ids`.

Supported notification values are `web`, `push`, and `email`. An empty list disables notifications. Omitting notifications during creation preserves the default selection. Both tools verify the saved ID, query parameters, name, and notification set. Inspect an uncertain result before considering another attempt.

## Conversations and sending messages

Use `list_conversations` to browse grouped inbox threads, `get_conversation` to read a thread, and `search_messages` to search a bounded set of recent threads and messages. Respect pagination and report incomplete search coverage. These tools do not send messages.

When the Torget listing ID is known, pass `listing_id` to `list_conversations`. It fetches the listing's conversation group directly. Keep the same `listing_id` and `unread_only` values when following `next_cursor`. The direct lookup does not include the listing title or status.

For 1–50 known listing IDs, use `list_conversations_many`. Set `message_limit` to include recent messages per conversation, or leave it at zero for summaries. An empty `conversations` list means FINN returned no conversations. Check `error` per listing and `message_error` per conversation. If a listing returns `next_cursor`, continue with `list_conversations` using that listing ID and cursor.

For compact message history, pass `message_fields=["body", "sent", "outgoing"]`. Use `get_conversation` with the message page's `older_cursor` as `before` to read older messages.

Use `download_conversation_attachment` to save an image from a FINN message. Get the conversation ID, message ID, and one-based attachment position from `get_conversation` or a batch that includes message IDs and attachments. Provide a local destination path in an existing directory.

Use `send_image_message` to send one local image in an existing conversation, with an optional caption. Get explicit authorization for the recipient, image, and caption before calling it.

Use `send_listing_message(listing_id, body)` to contact a seller from a listing. It reuses an existing conversation when available or creates a conversation with its first message. Use `send_message(conversation_id, body)` for an existing conversation. Both resolve the signed-in account ID internally and require an explicitly authorized message.

When `send_listing_message` returns `email_contact_only`, FINN lists email as the contact method and no send was attempted. Report the contact method and skip any retry through FINN messaging. An email is a separate action that requires a verified address and authorization for that channel.

Each send makes at most one message write and verifies the client message ID, body, and outgoing direction by reading back the message. For image messages, verification also checks the attachment ID. Only `verified=true` confirms sending. `write_request_accepted` alone is not confirmation. For `outcome=unconfirmed`, inspect the returned conversation and client message IDs; do not automatically send again.

## Write outcomes and deletion

For listing and photo updates, rely on returned readback verification. `outcome=unconfirmed` can mean the change succeeded but could not be confirmed. Inspect current state by ID before considering another write. `recovered_after_write_error=true` indicates that readback verified the change after a lost write response. Partial image uploads do not commit an incomplete requested image set. Do not use public-search absence or a UI mismatch as proof that a write failed.

Use `delete_listing(listing_id)` only for a specifically authorized deletion. FINN deletion is permanent. Report deletion only when `deleted=true` and `verified=true`; `already_absent=true` means no deletion was performed. After an unconfirmed deletion, inspect the same listing ID before any further action. Authentication failure or absence from public search does not prove deletion.
