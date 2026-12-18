# Live Streaming API

Flask REST API for a live-streaming social app (live streams with guests, flowers, coins,
diamonds, private chat, payouts). Live video runs on **VideoSDK**; coin purchases are verified
with **Google Play Billing**.

---

## 1. Setup

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

1. Create an empty PostgreSQL database (e.g. `live_streaming`).
2. Open `.env` and fill in `DATABASE_URL`, `VIDEOSDK_API_KEY`, `VIDEOSDK_SECRET`
   (and the Google Play values when you are ready to test purchases).
   `SECRET_KEY` and `JWT_SECRET_KEY` were already generated for you; generate new ones for production.
3. Create the tables. The first migration is already included (it was generated and applied on PostgreSQL 16 during testing), so just run:

```bash
flask --app app db upgrade
```
Do **not** run `flask db init` (the `migrations/` folder is already set up) and you do not need `flask db migrate` the first time.

4. Run it:

```bash
python app.py                                          # development, http://localhost:5000 (REST + WebSocket)
gunicorn -w 1 --threads 500 -b 0.0.0.0:$PORT app:app   # production
```

**Important for production:** use exactly **one worker** (`-w 1`). Who is online and who is in which live room is kept in memory
(no Redis, as agreed), so several worker processes would not see each other's connections. Each connected phone keeps one thread busy,
so set `--threads` to the number of simultaneous connections you expect (500 above = about 500 phones at once).
Beyond that, the next step is an async server plus Redis, which is a bigger change that needs your approval.
Your host/proxy must allow WebSocket upgrades (Render, Railway, Fly.io, Nginx with `Upgrade` headers all can).

When you later change `model/model.py`, run `flask --app app db migrate -m "describe change"` then `flask --app app db upgrade`.

### Environment variables (`.env`)

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` or `production`. In development, `forgot-password` also returns the reset token when SMTP is not set up. |
| `SECRET_KEY`, `JWT_SECRET_KEY` | Long random secrets. |
| `DATABASE_URL` | PostgreSQL URL. |
| `JWT_ACCESS_TOKEN_MINUTES` / `JWT_REFRESH_TOKEN_DAYS` | Token lifetimes (default 30 min / 30 days). |
| `VIDEOSDK_API_KEY`, `VIDEOSDK_SECRET` | From the VideoSDK dashboard. Never put these in the mobile app. |
| `GOOGLE_PLAY_PACKAGE_NAME` | Your Android app package name. |
| `GOOGLE_SERVICE_ACCOUNT_FILE` **or** `GOOGLE_SERVICE_ACCOUNT_JSON` | Service account that may read purchases (Play Console > Setup > API access > grant "View financial data" and "Manage orders"). Use the JSON variable on hosts without file storage. |
| `SOCKETIO_CORS_ORIGINS` | `*` or comma-separated website origins allowed to open WebSockets from a browser. Mobile apps are not affected. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional, for password-reset emails. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Login for the admin dashboard at `/admin` (section 17). Without them, admin login is refused. Use a long, unique password. |
| `ADMIN_SESSION_HOURS` | Optional. How long an admin stays logged in (default 8). |
| `ADMIN_COOKIE_SECURE` | Optional. The admin cookie is https-only when `APP_ENV=production`; set `false` only if you must test the production setting over plain http. |

---

## 2. Conventions

**Base URL:** `/api/v1`

**Authentication:** every endpoint except `register`, `login`, `forgot-password`, `reset-password` needs
`Authorization: Bearer <access_token>`. The refresh endpoint needs the **refresh** token instead.

**Success response**
```json
{ "success": true, "message": "Login successful.", "data": { } }
```

**Error response**
```json
{ "success": false, "message": "You do not have enough flowers.", "error_code": "insufficient_flowers" }
```
`error_code` is only present when the app may want to react to a specific case.

| Status | Meaning |
|---|---|
| 400 | Invalid input |
| 401 | Missing / invalid / expired token, or wrong login |
| 402 | Not enough coins / flowers / diamonds, or purchase not completed |
| 403 | Not allowed (not the host, blocked, not in the stream) |
| 404 | Not found |
| 409 | Conflict (duplicate, stream full, already requested...) |
| 502 / 503 | VideoSDK or Google Play problem / not configured |

**Pagination:** list endpoints accept `?page=1&per_page=20` (max 50). Chat messages use `?limit=30&before_id=123`.

**Dates** are ISO 8601 UTC, e.g. `2026-11-07T10:15:30Z`.

**Counts:** places that show counts return both a number and a display string, e.g.
`"followers_count": 1200000, "followers_display": "1.2M"`.

In the sections below only the `data` part of each response is shown.

---

## 3. Auth  `/api/v1/auth`

### POST `/auth/register`
```json
{ "email": "james@example.com", "username": "james_em", "password": "min8chars", "age": 21,
  "country": "NG", "referral_code": "K7QX4MPD" }
```
`age` is required and must be 18 or more, otherwise `403 underage` (the age itself is not stored). `country` (optional) is a 2-letter country code and is saved on the profile. `referral_code` (optional) is another user's code, see section 12.
Returns `201`:
```json
{ "user": { "id": 1, "email": "james@example.com", "username": "james_em" },
  "access_token": "...", "refresh_token": "..." }
```
Errors: `409 email_taken` / `username_taken`, `400 invalid_referral_code` (the code was typed but nobody owns it). Username: 3-30 letters, numbers, underscores (stored lowercase).
A wallet and profile are created automatically.

### POST `/auth/login`
```json
{ "email": "james@example.com", "password": "min8chars" }
```
Returns the same shape as register. Wrong details: `401 invalid_credentials`.

### POST `/auth/refresh`  (send the refresh token)
Returns `{ "access_token": "..." }`.

### POST `/auth/change-password`  (logged in)
```json
{ "current_password": "old password", "new_password": "min8chars" }
```
Wrong current password: `403 wrong_password`. The new password follows the same rules as registration and must differ from the old one.

### POST `/auth/forgot-password`
```json
{ "email": "james@example.com" }
```
Always answers the same message (so nobody can discover registered emails). A code valid for 30 minutes is emailed.
In `APP_ENV=development` without SMTP, `data.reset_token` is returned so you can test.

### POST `/auth/reset-password`
```json
{ "token": "code-from-email", "new_password": "newpassword123" }
```
Errors: `400 invalid_reset_token`.

---

## 4. Users and profiles  `/api/v1/users`

### GET `/users/me`
```json
{ "id": 1, "username": "james_em", "avatar_url": null, "email": "james@example.com",
  "bio": null, "country": null, "followers_count": 1200, "followers_display": "1.2K",
  "following_count": 10, "created_at": "..." }
```

### PUT `/users/me`
Send any of: `bio` (max 300), `avatar_url` (full http(s) link), `country` (2-letter code), `username` (3-30 letters/numbers/underscores, must be free: `409 username_taken`) and `email`.
Changing the **email** also needs `current_password` in the same body (`400 password_required`, `403 wrong_password`, `409 email_taken`). Everything is checked before anything is saved, so a rejected field changes nothing. Returns the updated profile. To change the password use `POST /auth/change-password`.
> The API stores an image **link**. It does not store uploaded files; upload images to your own storage (Firebase Storage, S3...) and send the URL.

### GET `/users?search=james`  (Friends screen)
```json
{ "users": [ { "id": 2, "username": "amy", "avatar_url": null,
               "followers_count": 5, "followers_display": "5", "is_following": false } ],
  "page": 1, "per_page": 20 }
```
Blocked users (in either direction) and yourself are not listed.

### GET `/users/<id>`  (public profile)
Same fields as `/users/me` (without email) plus:
```json
{ "is_self": false, "is_following": true, "is_blocked": false,
  "live_stream": { "id": 12, "title": "Hello", "started_at": "...", "viewer_count": 34 } }
```
`live_stream` is `null` when the person is not live: show *"No live stream. This person is not yet live."*

### POST `/users/<id>/block`  and  DELETE `/users/<id>/block`
Blocking applies to the **user**, not one session: their streams disappear from your Home feed, follows between you are removed,
and you cannot message each other. Returns `{ "is_blocked": true }`.

### GET `/users/blocked`
`{ "users": [ { "id", "username", "avatar_url" } ] }`

---

## 5. Following  `/api/v1/follows`

| Method | Path | Notes |
|---|---|---|
| POST | `/follows/<user_id>` | Follow. |
| DELETE | `/follows/<user_id>` | Unfollow. |
| GET | `/follows/followers` | Your followers. Add `?user_id=7` for someone else's. |
| GET | `/follows/following` | Who you follow. Add `?user_id=7` for someone else's. |

Follow/unfollow return `{ "is_following": true, "followers_count": 13 }`. List endpoints return the same user rows as `/users`.

---

## 6. Live streaming  `/api/v1/live`

### How a stream works

1. **Host:** `POST /live/streams` (creates the VideoSDK room and returns `room_id`, `participant_id`, `token`) → the app joins the
   VideoSDK room with that token → `POST /live/streams/<id>/start`. The stream now shows on Home.
2. **Viewer:** `GET /live/streams` (Home feed) → `POST /live/streams/<id>/join` (returns the token) → join the VideoSDK room.
3. **Guest:** viewer calls `POST .../requests` → host sees it in `GET .../requests` (and gets a notification) → host calls
   `.../approve` → the viewer is now a `guest`. The app is told instantly by the `join_request:update` WebSocket event, then should call `POST .../join` again; it returns `"role": "guest"` and the app
   starts publishing camera/mic.
4. **Host removes a guest:** `POST .../participants/<user_id>/remove`.
5. **Host ends:** `POST /live/streams/<id>/end`. The VideoSDK room is deactivated.

Use the `participant_id` from the response as VideoSDK `participantId`.
The stage (host + guests) is limited by the `max_participants` setting (default 9).

### POST `/live/streams`   (body optional: `{ "title": "My stream" }`)
Returns `201`:
```json
{ "stream": { "id": 12, "title": "My stream", "status": "created", "like_count": 0, "viewer_count": 0,
              "viewer_count_display": "0", "max_participants": 9, "started_at": null,
              "host": { "id": 1, "username": "...": "...", "avatar_url": null } },
  "role": "host", "room_id": "abcd-efgh-ijkl", "participant_id": "1", "token": "<videosdk token>" }
```
Errors: `409 stream_already_active` (a host can only have one unfinished stream), `502 videosdk_error`.

### GET `/live/streams`  (Home feed)
```json
{ "streams": [ { "id": 12, "title": "...", "status": "live", "like_count": 3, "viewer_count": 1000,
                 "viewer_count_display": "1K", "max_participants": 9, "started_at": "...",
                 "host": { "id": 1, "username": "...": "...", "avatar_url": null, "is_following": false } } ],
  "page": 1, "per_page": 20 }
```
Streams of hosts you blocked (or who blocked you) and your own stream are excluded. Truncate long names in the app (`James Em...`).

### GET `/live/streams/<id>`
Stream info plus `participants`: `[ { "id", "username", "avatar_url", "role": "host" | "guest" } ]` (the people on stage).
Use each participant's `id` as `recipient_id` when sending flowers.

### POST `/live/streams/<id>/start`  ·  POST `/live/streams/<id>/end`
Host only. Return `{ "stream": { ... } }`.

### POST `/live/streams/<id>/join`
Returns the same shape as *create stream* with `"role"` = `host`, `guest` or `viewer`. Safe to call again.
Errors: `409 stream_not_live`, `403 blocked`.

### POST `/live/streams/<id>/leave`
Viewers/guests only (the host must end the stream). Returns `{}`.

### PUT `/live/streams/<id>/overlay`   (host)
`{ "text": "Welcome!", "x": 0.5, "y": 0.6 }` – the text box on top of the video (max 100 characters, an empty `text` removes it, phone numbers are refused with `400 phone_not_allowed`). `x` and `y` (0 to 1) are its position inside the free space of the video area. Everyone in the room gets `stream:overlay` with `{ stream_id, text, x, y }`; `GET /live/streams/<id>` and the `stream:join` answer carry `overlay` too.

### POST `/live/streams/<id>/report`
`{ "reason": "nudity" | "harassment" | "scam" | "violence" | "underage" | "other", "details": "what happened (max 500)" }` → `201`. Shown on the admin Reports page. Sending again while the first report is still new updates it.

### POST `/live/streams/<id>/like`
Returns `{ "like_count": 4 }`. You must have joined first (`403 not_in_stream`).

### POST `/live/streams/<id>/requests`   (viewer: request to join as guest)
Returns `201`:
```json
{ "request": { "id": 5, "stream_id": 12, "status": "pending", "created_at": "...",
               "user": { "id": 3, "username": "...": "...", "avatar_url": null } } }
```
Errors: `409 request_pending`, `409 already_guest`, `409 stream_full`.

### GET `/live/streams/<id>/requests`   (host)
`{ "requests": [ { "id": 5, "status": "pending", "user": { ... } } ] }`: the data for the right-hand request grid (photo, name, Approve).

### POST `/live/streams/<id>/requests/<request_id>/approve`  ·  `.../reject`   (host)
Approve returns `{ "request": {...}, "guest": { "id", ..., "role": "guest" } }`.
Errors: `409 stream_full`, `409 requester_left`, `409 request_not_pending`.

### POST `/live/streams/<id>/participants/<user_id>/remove`   (host)
Returns `{ "removed_user_id": 3, "kicked": true }`. The guest is kicked from the VideoSDK room and becomes a viewer who may rejoin.
If `kicked` is `false`, VideoSDK could not be reached; the app should also stop that guest's video.

### POST `/live/streams/<id>/heartbeat`   (host, viewer or guest)
Sent every ~10 seconds by the live screen. Answer: `{ "stream_id", "status" }` (`status` is `ended` when the live is over, so the app can close the screen).
For the host it records "the host is still here" in the database (`live_streams.host_last_seen`), which is what keeps the stream from being ended by mistake.
For a viewer or guest it puts them back on the stream if their connection had only dropped. `GET /live/streams/mine/active` (host) and `GET /live/streams/<id>` also count as a heartbeat.

### Inviting a viewer to the stage (host → viewer)
| Method | Path | Who | What it does |
|---|---|---|---|
| POST | `/live/streams/<id>/invites` `{ "user_id": 7 }` | host | Sends an invitation to a viewer who is watching right now. Answer: `{ "invite": {...} }` |
| POST | `/live/streams/<id>/invites/<invite_id>/accept` | the invited viewer | The viewer becomes a guest at once. Answer: `{ "invite", "guest" }`; then call `/join` again to get the guest role/token |
| POST | `/live/streams/<id>/invites/<invite_id>/reject` | the invited viewer | The host is told on the live screen |

`invite` is `{ "id", "stream_id", "status": "pending", "created_at", "expires_in", "title", "host": {user card}, "user": {user card} }`. An invitation expires after 60 seconds (`409 invite_expired`).
Errors on invite: `404 not_in_stream`, `409 already_guest`, `409 invite_pending`, `409 request_pending` (they already asked to join: approve that instead), `409 stream_full`, `403 blocked`.
`GET /live/streams/<id>/viewers` (host) now returns `role` and `invited` (true while an invitation is waiting) for every person, so the list can show an **Invite** or **Invited** button.

### Gifts: flower and the other items
| Method | Path | What it does |
|---|---|---|
| GET | `/gifts/items` | The gifts the app shows in its gift sheet: `{ "items": [ { "id", "code", "name", "flower_cost" } ] }` (active items only, in the admin's order) |
| POST | `/gifts/flowers` | Sends a gift to someone on stage: `{ "stream_id", "recipient_id", "quantity", "item": "golden_crown", "request_id": "uuid" }` |

`item` is optional (without it the original flower is sent, so older apps keep working). The standard items are `flower`, `golden_crown`, `love_rocket` and `diamond_ring`; the picture of each is built into the app.
One item costs `flower_cost` flowers (default 1, so every item starts at the price of a flower). Sending 3 crowns at a price of 10 costs 30 flowers from the sender's flower balance, and the receiver earns diamonds from the flowers spent. Flowers are bought with coins as before. The answer is `{ "gift", "duplicate", "flowers_left" }`; sending the same `request_id` twice charges once. Errors: `402 insufficient_flowers`, `404 item_unavailable`, `400` when one tap would cost more than 1000 flowers.
`flower:new` now also carries `item` (`{ "code", "name" }`), `flowers_spent` and the sender's `request_id`, so the sender's own app can skip the echo of an animation it already played.
The admin changes each item's price, name, order and visibility under **Gift items** in the admin dashboard (`GET /admin/api/gift-items`, `PUT /admin/api/gift-items/<id>` with `flower_cost`, `name`, `sort_order`, `is_active`).

### Diamonds on each video tile
`stream:participants`, `GET /live/streams/<id>` (`participants`) and `flower:new` carry the diamonds each person earned **during this live**:
`participants[].diamonds`, and `flower:new.recipient_diamonds` (the recipient's new total). The app shows it on the guest's tile and formats it like TikTok (`999`, `1.0K`, `1.2K`, `12.3K`).

### Comments, flower animations and live counts
These run over **WebSocket** (section 16), not REST: send comments with the `comment:send` event and listen for `comment:new`, `flower:new`,
`stream:viewer_count`, `stream:like_count`, `stream:participants` and `stream:ended`. REST stays the source of truth for joining, likes, requests and gifts;
the server then pushes the resulting events to everyone in the live room.

> **Security note:** the VideoSDK token does not distinguish viewers from guests; the app must join viewers in VideoSDK's receive-only (viewer) mode as described in
> VideoSDK's interactive live streaming docs. Only join as a publisher when the API says `"role"` is `host` or `guest`.

---

## 7. Messaging  `/api/v1/messages`

### POST `/messages/send`
```json
{ "receiver_id": 2, "body": "Hello!" }
```
Returns `201`:
```json
{ "message": { "id": 40, "conversation_id": 7, "sender_id": 1, "receiver_id": 2, "body": "Hello!",
               "status": "sent", "is_mine": true, "created_at": "...", "delivered_at": null, "read_at": null } }
```
Creates the conversation automatically on the first message. Max 2000 characters. `403 blocked` if either user blocked the other.

### GET `/messages/conversations`  (Chat list, newest first)
```json
{ "conversations": [ { "conversation_id": 7,
    "user": { "id": 2, "username": "amy", "avatar_url": null },
    "last_message": { "id": 40, "body": "Hello!", "sender_id": 1, "status": "sent", "created_at": "..." },
    "unread_count": 0, "last_message_at": "..." } ],
  "page": 1, "per_page": 20 }
```
An empty `conversations` array means: show *"No messages yet."*

### GET `/messages/conversations/<id>/messages?limit=30&before_id=`
Messages in chronological order (oldest first). To load older messages, call again with `before_id=<next_before_id>`.
```json
{ "conversation_id": 7, "user": { ... }, "messages": [ { ... } ], "has_more": false, "next_before_id": null }
```

### POST `/messages/conversations/<id>/read`
Marks messages sent to you as read. Returns `{ "unread_count": 0 }`.

**Delivery ticks:** `status` is `sent` (✓), `delivered` (✓✓ grey) or `read` (✓✓ blue). The clock icon ("sending") is shown by the
app until the send request succeeds. Messages become `delivered` when the receiver loads their chat list or conversation, and `read` after the `/read` call.
Status changes and new messages are pushed live over WebSocket (`message:new`, `message:status`), see section 16.

---

## 8. Notifications  `/api/v1/notifications`

| Method | Path | Notes |
|---|---|---|
| GET | `/notifications` | `{ "notifications": [ { "id", "type", "title", "body", "is_read", "created_at" } ], "unread_count": 2, "page", "per_page" }` |
| POST | `/notifications/<id>/read` | Returns `{ "notification": {...} }` |
| POST | `/notifications/read-all` | Returns `{ "unread_count": 0 }` |

Types created today: `new_follower`, `new_message`, `join_request`, `join_request_approved`, `join_request_rejected`, `removed_from_stream`.

---

## 9. Wallet  `/api/v1/wallet`

### GET `/wallet`
```json
{ "coins": 100, "flowers": 20, "diamonds": 7, "flowers_toward_next_diamond": 1 }
```
`flowers_toward_next_diamond` are received flowers that do not make a whole diamond yet (1 of the 2 needed).

### GET `/wallet/transactions?asset=coins`
`asset` is optional (`coins`, `flowers`, `diamonds`).
```json
{ "transactions": [ { "id": 9, "type": "flower_sent", "asset": "flowers", "amount": -5, "balance_after": 15,
                      "reference": "gift:ab12...", "description": "Sent 5 flowers", "created_at": "..." } ], "page": 1, "per_page": 20 }
```
Types: `coin_purchase`, `flower_purchase`, `flower_sent`, `diamond_earned`, `withdrawal`, `withdrawal_refund`.

### GET `/wallet/rates`
```json
{ "coins_per_flower": 2, "flowers_per_diamond": 2, "diamonds_per_flower": 1, "usd_per_diamond": "0.20", "max_participants": 9 }
```

**There is no endpoint that lets the app set a balance.** Balances change only inside the purchase, gift and payout services.

---

## 10. Purchases and gifts  `/api/v1`

### GET `/purchases/coin-packages`
```json
{ "packages": [ { "product_id": "coins_5", "coins": 5 }, { "product_id": "coins_10", "coins": 10 } ] }
```
Default packages: 5, 10, 15, 20, 25, 30, 35, 40, 100, 500 coins (`coins_5`, `coins_10`...). Create **consumable in-app products with the same ids**
in Google Play Console. Prices are not stored here: the app reads the local-currency price from Google Play Billing.
To change packages, edit the `coin_packages` table.

### POST `/purchases/coins/verify`
After a successful Google Play purchase, the app sends:
```json
{ "product_id": "coins_10", "purchase_token": "<token from Google Play>" }
```
The server asks Google whether the purchase is real, credits the coins stored in `coin_packages` (never an amount sent by the app), records it,
and acknowledges the purchase.
```json
{ "purchase": { "id": 1, "product_id": "coins_10", "coins": 10, "order_id": "GPA...", "status": "completed", "created_at": "..." },
  "coins_added": 10, "duplicate": false, "wallet": { "coins": 10, "flowers": 0, "diamonds": 0, "flowers_toward_next_diamond": 0 } }
```
Sending the same token again returns `"duplicate": true, "coins_added": 0` (coins are never credited twice).
Errors: `400 unknown_product`, `400 invalid_purchase`, `402 purchase_not_completed`, `409 purchase_already_used` (token belongs to another user), `503 play_not_configured`.
After the server confirms, the app should **consume** the product in Google Play Billing so the user can buy it again.

### GET `/purchases/history`
`{ "purchases": [ {...} ], "page": 1, "per_page": 20 }`

### POST `/purchases/flowers`  (Buy Flowers screen)
```json
{ "quantity": 5, "pay_with": "coins" }
```
`pay_with` is `coins` (default 2 coins = 1 flower) or `diamonds` (default 1 diamond = 1 flower). Diamonds spent this way can no longer be withdrawn.
```json
{ "flowers_bought": 5, "cost": 10, "paid_with": "coins", "wallet": { "coins": 0, "flowers": 5, "diamonds": 0, "flowers_toward_next_diamond": 0 } }
```
Errors: `402 insufficient_coins`, `402 insufficient_diamonds`. Max 10,000 flowers per purchase.

### POST `/gifts/flowers`  (send flowers during a stream)
```json
{ "stream_id": 12, "recipient_id": 1, "quantity": 5, "request_id": "6f1c0c1e-unique-per-tap" }
```
- `recipient_id` is the person the viewer selected: the host (default) or any guest on stage.
- `request_id` is optional but recommended: generate a new UUID per tap. If the request is retried with the same id (bad network), the flowers are charged only once (`"duplicate": true`).
- The sender must have joined the stream. You cannot send to yourself or to someone who is not on stage. Max 1,000 flowers per request.

```json
{ "gift": { "id": 3, "stream_id": 12, "sender_id": 4, "recipient_id": 1, "quantity": 5, "diamonds_earned": 2, "created_at": "..." },
  "duplicate": false, "flowers_left": 15 }
```
The sender loses the flowers; the recipient earns diamonds (default 2 flowers = 1 diamond, with leftovers carried forward).
`402 insufficient_flowers` means: show "insufficient flowers" and offer the Buy Flowers screen.
Everyone in the live room also receives a `flower:new` WebSocket event, so you can play the animation.
Diamonds cannot be sent directly. Only flowers can.

---

## 11. Payouts  `/api/v1/payouts`

Only **diamonds** can be withdrawn.

### GET `/payouts/summary`  (decides which Payout screen to show)
```json
{ "diamonds": 50, "usd_per_diamond": "0.20", "available_usd": "10.00", "has_payment_method": true, "payment_methods": [ {...} ] }
```
`has_payment_method: false` → show the **Add Payment Method** form. Otherwise show the withdrawal form.

### GET `/payouts/calculate?diamonds=50&currency=NGN`
```json
{ "diamonds": 50, "usd_per_diamond": "0.20", "usd_amount": "10.00", "currency": "NGN", "exchange_rate": "1500", "local_amount": "15000.00" }
```
`local_amount` is `null` for USD, or when live exchange rates could not be loaded at that moment (see *Settings* below).

### GET `/payouts/payment-methods`  ·  POST `/payouts/payment-methods`  ·  PUT `/payouts/payment-methods/<id>`
```json
{ "country": "US", "currency": "USD", "account_name": "James Emmanuel", "bank_name": "Chase",
  "account_number": "123456789", "routing_number": "021000021", "is_default": true }
```
Optional: `swift_code`, `extra_details` (object, e.g. `{ "iban": "..." }`), `is_default`. Country rules: `US` requires `routing_number`; `NG` needs neither;
every other country requires `swift_code`. Responses show only a masked account number (`"account_number_masked": "*****6789"`).
Maximum 5 payment methods per user. `PUT` accepts any subset of fields.

### POST `/payouts/withdrawals`
```json
{ "diamonds": 50, "payment_method_id": 1 }
```
Returns `201`:
```json
{ "withdrawal": { "id": 1, "diamonds": 50, "usd_per_diamond": "0.2000", "usd_amount": "10.00", "local_currency": null,
                  "local_amount": null, "status": "pending", "payment_method_id": 1, "admin_note": null,
                  "created_at": "...", "updated_at": "..." },
  "diamonds_left": 0 }
```
The diamonds are taken from the wallet immediately so they cannot be spent twice. Errors: `402 insufficient_diamonds`, `404` (payment method is not yours).
Statuses: `pending` → `approved` → `processing` → `completed`, or `rejected` (diamonds are refunded).

### GET `/payouts/withdrawals`  ·  GET `/payouts/withdrawals/<id>`
List / details of your withdrawals.

---

## 12. Referrals  `/api/v1/referrals`

Every user has a unique `referral_code` (8 characters, created at registration; existing users got one from the migration).
A new user can type a friend's code on the register screen. When that new user makes their **first coin purchase**, the friend (the referrer)
receives **5%** of the coins bought. The reward is paid by the platform: nothing is deducted from the buyer, who still gets every coin they paid for.

- The reward is credited to the referrer's wallet as a `referral_reward` transaction and a `referral_reward` notification is sent.
- Only the first purchase counts (one reward per referred user, enforced by a unique key in `referral_rewards`).
- Coins are whole numbers, so the reward is rounded to the nearest coin with a minimum of 1 (100 coins → 5, 500 → 25, 5 → 1).
- The percentage is the `referral_percent` setting (section 13).

### GET `/referrals/summary`  (top of the Referrals screen)
```json
{ "referral_code": "K7QX4MPD", "reward_percent": 5, "total_referrals": 3, "total_earned_coins": 11 }
```

### GET `/referrals?page=1&per_page=20`  (people you referred, newest first)
```json
{ "referrals": [ { "id": 9, "username": "bob": "Bob", "avatar_url": null,
                   "joined_at": "...", "coins_earned": 5, "has_purchased": true } ],
  "page": 1, "per_page": 20 }
```
`coins_earned` is 0 and `has_purchased` is false until that person makes their first purchase.

---

## 13. Admin-configurable settings

Conversion rates live in the `app_settings` table (`name`, `value`). Change them from the admin dashboard (section 17, *Prices & settings*) or directly in the database. If a row is missing, the default is used.
Changes apply immediately, with no app update.

| name | default | meaning |
|---|---|---|
| `coins_per_flower` | 2 | coins needed for 1 flower |
| `flowers_per_diamond` | 2 | flowers a receiver needs for 1 diamond |
| `diamonds_per_flower` | 1 | diamonds needed to buy 1 flower |
| `usd_per_diamond` | 0.20 | withdrawal value of 1 diamond in USD |
| `max_participants` | 9 | host + guests on stage (applies to new streams) |
| `referral_percent` | 5 | % of a referred user's first coin purchase paid to the person who referred them |

Currency conversion is **automatic and worldwide**: there are no per-currency rates to maintain. `services/exchange_rate_service.py`
loads live market rates (free ExchangeRate-API open endpoint, no key needed, 150+ currencies), keeps them in memory for 6 hours
and falls back to the last good rates if the provider is down. Rates By [Exchange Rate API](https://www.exchangerate-api.com).

Example:
```sql
INSERT INTO app_settings (name, value, updated_at) VALUES ('usd_per_diamond', '0.25', now())
ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value, updated_at = now();
```
Withdrawal status changes (`approved`, `processing`, `completed`, `rejected`) are done from the admin dashboard through
`payout_service.update_withdrawal_status()`. No public (mobile-app) endpoint exists for that on purpose.

---

## 14. Project layout

```
app.py  extensions.py  blueprint.py  routes.py  sockets.py (WebSocket events)  requirements.txt  .env  .env.example  .gitignore
admin_routes.py         admin dashboard pages and /admin/api endpoints (section 17)
admin_ui/               the dashboard's HTML, CSS and JavaScript (no build step)
model/model.py          all database models
repository/             database queries only
services/               business logic (videosdk_service.py is the only file that calls VideoSDK,
                        realtime_service.py queues/sends WebSocket events)
migrations/             managed by Flask-Migrate
```

Home feed posts live in `model/model.py` (Post, PostImage, PostLike, PostComment), `repository/post_repository.py`,
`services/post_service.py` and the `/api/v1/posts` routes (section 18).

### Host moderation (mute)

Host only, and only for the guests the host approved to be on the live with him. A muted guest's microphone is switched off and nobody is removed from the stream. Viewers cannot be muted and can always comment. Muting a person who is not a guest answers `400` (`error_code: "not_a_guest"`).

| Method | Path | What it does |
|---|---|---|
| POST | `/api/v1/live/streams/<id>/participants/<user_id>/mute` | Mute one guest on the stage |
| POST | `/api/v1/live/streams/<id>/participants/<user_id>/unmute` | Unmute them |
| POST | `/api/v1/live/streams/<id>/mute-all` | Mute every guest on the stage (guests approved later start muted until unmute-all) |
| POST | `/api/v1/live/streams/<id>/unmute-all` | Unmute every guest |

Each answer carries `{ "muted", "all_muted", "muted_user_ids" }`. `GET .../viewers` is a plain list of viewers (no mute fields); the `muted` flag is on the stage participants.
The `stream:join` acknowledgement and the join/create responses carry `"muted"` for the caller.

## 15. How money safety works

- Wallet rows are locked (`SELECT ... FOR UPDATE`) before any balance change, and everything commits or rolls back together.
- The database refuses negative balances (check constraints).
- Every balance change is recorded in `transactions`.
- Google Play tokens are unique in the database: a purchase can never be credited twice.
- Gift retries with the same `request_id` are charged once.
- Coin amounts come from `coin_packages`, never from the request.
- A referral reward is created in the same transaction as the purchase, and only once per referred user.

---

## 16. WebSocket (real time)

Socket.IO over WebSocket, same host and port as the REST API (path `/socket.io`). In Flutter use the `socket_io_client` package.

```dart
final socket = IO.io(baseUrl, IO.OptionBuilder()
    .setTransports(['websocket'])
    .setAuth({'token': accessToken})      // the normal ACCESS token
    .disableAutoConnect().build());
socket.connect();
socket.on('comment:new', (data) { /* add to the comments list */ });
socket.emitWithAck('comment:send', {'stream_id': 12, 'text': 'Hi!'}, ack: (res) { /* res['success'] */ });
```
A missing, expired or refresh token refuses the connection. When your access token is refreshed, reconnect with the new one.
After connecting you receive `connected` `{ "user_id": 1 }`. Every user automatically gets a private room, so chat, notifications and
join-request answers arrive without any setup.

### Entering a live room
1. Call REST `POST /live/streams/<id>/join` (host: after `create`).
2. Emit `stream:join` `{ "stream_id": 12 }` → ack `data`: `{ "stream_id", "role", "viewer_count", "like_count" }`.
   You only get comments, flowers and counts after this step. Without a prior REST join you get `403 not_in_stream`.
3. When leaving: REST `POST .../leave`, and emit `stream:leave` (or just close the socket).

### Client → server events (each is answered with an acknowledgement)
Acknowledgement shape is the same as REST: `{ "success": true, "message": "OK", "data": {...} }` or `{ "success": false, "message": "...", "error_code": "..." }`.

| Event | Data | Notes |
|---|---|---|
| `stream:join` | `{ "stream_id" }` | See above. |
| `stream:leave` | `{ "stream_id" }` | Leaves the live room only. |
| `comment:send` | `{ "stream_id", "text" }` | 1-200 characters, about 2 per second per user (`429 rate_limited`). Everyone in the room receives `comment:new`. Comments are not stored. |
| `message:send` | `{ "receiver_id", "body" }` | Same as REST `/messages/send`. Ack `data`: `{ "message": {...} }`. |
| `message:read` | `{ "conversation_id" }` | Same as REST `/messages/conversations/<id>/read`. |

### Server → client events
| Event | Sent to | Payload |
|---|---|---|
| `comment:new` | live room | `{ "stream_id", "user": {id, username, avatar_url}, "text", "created_at" }` |
| `flower:new` | live room | `{ "gift_id", "stream_id", "quantity", "sender": {user card}, "recipient": {user card}, "recipient_diamonds", "created_at" }`: show sender photo + name + flower animation with `×quantity` |
| `stream:viewer_count` | live room | `{ "stream_id", "viewer_count", "viewer_count_display" }` (e.g. `"1.2K"`) |
| `stream:like_count` | live room | `{ "stream_id", "like_count" }` |
| `stream:participants` | live room | `{ "stream_id", "participants": [ {user card, "role": "host" or "guest", "muted", "diamonds"} ] }`: rebuild the video grid |
| `stream:ended` | live room | `{ "stream_id" }`: close the screen; the server then empties the room |
| `join_request:new` | the host | `{ "stream_id", "request": { "id", "status", "user": {user card} } }`: add a tile with an Approve button |
| `invite:new` | the invited viewer | `{ "stream_id", "invite": {...} }`: show an Accept / Reject pop-up. An invitation sent while the socket was down is returned as `pending_invite` in the `stream:join` acknowledgement |
| `invite:update` | the host and the invited viewer | `{ "stream_id", "invite_id", "status": "accepted" or "rejected", "user": {user card} }`: tell the host on the live screen (e.g. "Ann declined your invitation") |
| `join_request:update` | the requester | `{ "stream_id", "request_id", "status": "approved" or "rejected" }`: if approved, call REST `/join` again to get the guest role |
| `stream:mute` | a guest who was muted/unmuted, one event per guest, also for mute-all/unmute-all (their private room) | `{ "stream_id", "muted" }`: a guest must switch the microphone off (and may not switch it on) while `muted` is true; comments are never blocked by a mute |
| `stream:mute_state` | the host's private room | `{ "stream_id", "all_muted", "muted_user_ids": [...] }`: lets the host screen show who is muted |
| `feed:changed` | every connected app | `{ "reason": "live_started" \| "live_ended" \| "post_created" \| "post_deleted", ... }`: the Home screen reloads its feed by itself |
| `stream:removed` | a removed guest | `{ "stream_id" }`: stop publishing video; you may stay as a viewer |
| `message:new` | chat receiver | a message object (same as REST, `is_mine: false`) |
| `message:status` | chat sender | `{ "conversation_id", "status": "delivered" or "read" }`: update the ticks |
| `notification:new` | the user | a notification object (same as REST) |

Events are sent only **after** the database change succeeded, so a failed request never produces a ghost event.

### Behaviour you should know
- **Delivered ticks:** a message is `delivered` immediately if the receiver is connected, otherwise as soon as they connect (the sender gets `message:status`).
- **Dropped connections:** if a viewer's or guest's socket disconnects and does not reconnect within 15 seconds, they are treated as having left the stream
  (viewer count updates; a guest loses the stage). After reconnecting later, call REST `/join` again, then `stream:join`. The host is never removed automatically;
  the host must call `/end`.
- **Missed events:** WebSocket events are live-only. After a reconnect, reload state with REST (`GET /live/streams/<id>`, `GET /messages/conversations`, `GET /notifications`).
- **Limits:** one worker process (see section 1). Presence and rooms live in memory and reset when the server restarts; clients should auto-reconnect.

---

## 17. Admin dashboard

A web dashboard for running the platform. Open **`/admin`** in a browser; you are sent to **`/admin/login`** first.

### Set up
Add these to the server environment (your `.env` locally, or the host's environment settings in production). **Never commit the `.env` file.**

```
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=a-long-unique-password
```
Restart the server after changing them. Changing `ADMIN_PASSWORD` logs the admin out everywhere. No database migration is needed.

### What it does
| Page | What you can do |
|---|---|
The navigation is a sidebar on desktop and a hamburger menu on phones and tablets.

| Page | What you can do |
|---|---|
| Overview | Total users, live streams now, coins purchased (all time / today / 7 / 30 days), and a shortcut to withdrawal requests when any are waiting. |
| Users | Search and list users with their coins, flowers, diamonds and total coins purchased. Open a user for wallet history, purchases and withdrawals. |
| Coin purchases | Total coins purchased, totals per package, and every verified purchase (searchable). |
| Withdrawal requests | A list of requests (filter by status; a badge in the sidebar counts the pending ones). Click a request to open its details: full bank details with copy buttons so you can pay manually, then move it `pending` → `approved` → `processing` → `completed`, or `rejected` (diamonds are refunded). The user gets a notification at each step. Completed and rejected requests are final. |
| Live streams | Active streams with viewers and likes (auto-refreshes). **End stream** closes it for the host and every viewer, the same as the host pressing End. |
| Prices & settings | Coins per flower, diamonds per flower, flowers per diamond, USD value of a diamond, max people on stage and referral %. Also shows whether live currency rates are working. |
| Coin packages | The number of coins each store product gives, and which packages are active. |

Currency conversion is automatic (live market rates for every country), so nothing needs to be typed in for exchange rates.
The real-money price of a coin package is set in Google Play Console; the dashboard only changes how many coins a package gives.

### Security
- One admin account from the environment; nothing about the admin is stored in the database.
- The session is a signed, HttpOnly cookie limited to `/admin` (https-only in production, `SameSite=Lax`), expiring after `ADMIN_SESSION_HOURS`.
- 8 wrong passwords from one address lock that address out for 15 minutes.
- Every change request also needs an `X-Requested-With` header (CSRF protection), and admin responses are never cached.
- The mobile app's tokens do not work on admin endpoints, and the admin session does not work on `/api/v1`.

### Admin endpoints (all JSON, all need the admin session)
`POST /admin/api/login`, `POST /admin/api/logout`, `GET /admin/api/me`, `GET /admin/api/overview`,
`GET /admin/api/users?search=&page=&per_page=`, `GET /admin/api/users/<id>`, `GET /admin/api/purchases?search=`,
`GET /admin/api/withdrawals?status=`, `GET /admin/api/withdrawals/<id>`, `POST /admin/api/withdrawals/<id>/status` (`{ "status", "note" }`),
`GET /admin/api/live-streams?status=active|live|ended|all`, `POST /admin/api/live-streams/<id>/end`,
`GET|PUT /admin/api/settings`,
`GET|POST /admin/api/coin-packages`, `PUT /admin/api/coin-packages/<id>`.

## 18. Home feed posts  `/api/v1/posts`

The Home screen is a social feed: posts (text and/or pictures) with likes and comments, and a "Live now"
section placed right after the first post. After pulling this update run `flask --app app db upgrade`
(adds the `posts`, `post_images`, `post_likes` and `post_comments` tables).

Pictures are saved in `UPLOAD_FOLDER/posts` (same rules as profile pictures: JPG, PNG or WEBP, real file
signature checked). Max 10 pictures per post, 8 MB each. On hosts with a temporary disk (e.g. Render free
tier) use a persistent disk for `UPLOAD_FOLDER`, otherwise pictures disappear on redeploy.

### GET `/posts/feed?page=1&per_page=10`  (Home feed)
```json
{ "data": { "items": [
    { "type": "post", "post": { "id": 7, "user": {"id": 3, "username": "amy", "avatar_url": null, "is_following": true},
        "caption": "Hello", "images": [{"id": 1, "url": "https://.../api/v1/posts/images/post3_ab12.jpg"}],
        "like_count": 12, "like_display": "12", "comment_count": 2, "comment_display": "2",
        "is_liked": false, "is_mine": false, "created_at": "2026-11-26T10:00:00Z" } },
    { "type": "live_section", "streams": [ /* same shape as GET /live/streams items */ ] },
    { "type": "post", "post": { } } ],
  "page": 1, "per_page": 10, "has_more": true } }
```
* The feed is **suggested**, not just newest first. Each post from the last 30 days gets a score:
  `(likes + 2 x comments + 3) / (age_in_hours + 2) ^ 1.4`, x1.8 if you follow the author, x1.2 for your own posts,
  x1.1 if it has pictures, and a small +-15% variety that changes every 30 minutes (so the feed feels fresh but
  does not reshuffle while you scroll). Blocked users (both directions) never appear.
* `live_section` appears **only on page 1**, right after the first post (first item if there are no posts).
  Live streams of people you follow come first, then bigger audiences. It is left out when nobody is live.
  Tapping a live card opens the normal live viewer (`POST /live/streams/<id>/join`).

### POST `/posts`  (create)
`multipart/form-data` with `caption` (optional text, max 2000) and `images` (0 to 10 files). JSON `{ "caption": "..." }`
also works for text-only posts. At least a caption or one picture is required. Returns the post (201).

### GET `/posts/<id>`  ·  DELETE `/posts/<id>`  (only the author)

### POST `/posts/<id>/like`  ·  DELETE `/posts/<id>/like`
Both are idempotent. Return `{ "post_id", "is_liked", "like_count", "like_display" }`.

### GET `/posts/<id>/comments?page=1&per_page=20`  (newest first)
`{ "comments": [ { "id", "post_id", "user": {...}, "text", "created_at" } ], "comment_count", "page", "per_page", "has_more" }`

### POST `/posts/<id>/comments`  `{ "text": "Nice!" }`  (max 500 characters)
Returns the comment plus the new `comment_count`. DELETE `/posts/<id>/comments/<comment_id>` can be used by the
comment's author or the post's author.

### GET `/posts/images/<filename>`  (public, cached)

Notifications: the post's author gets a `post_like` or `post_comment` notification (and the real-time
`notification:new` event) when someone else likes or comments.

---

## Live-stream additions

- `GET /api/v1/live/streams/mine/active` returns the host's own open stream (`{"stream": null}` when none), so the app can offer to rejoin it.
- `GET /api/v1/live/streams/<id>/viewers` (host only) lists the people watching right now.
- **Automatic end:** every 30 seconds the server checks all open streams. A stream is ended automatically (viewers receive `stream:ended`) only when **both** signals say the host is gone for 5 minutes: the host is not inside the live room, **and** the host's app has not talked to the server (heartbeat, `mine/active`, stream details, `stream:join`) in that time. The "host last seen" time is stored in the database, so a socket that dropped without rejoining the room, or a server restart (every open stream gets a fresh time at start-up), no longer ends a healthy live. `HOST_ABSENT_LIMIT_SECONDS` (default 300, minimum 60) changes the 5 minutes; `DISABLE_HOST_WATCHDOG=true` turns the check off.
- **Dropped connections:** when a viewer's or guest's socket stays closed for 30 seconds they are marked `dropped` (not `left`). The next time their app talks to the server (heartbeat, stream details, like, request to join, flowers, `stream:join`, or `/join` again) they are put back; a guest keeps the stage spot for 2 minutes if there is still room. Someone who pressed Leave, or was removed by the host, is never put back automatically.
- Run the database migration after updating (`flask --app app db upgrade`): it adds `live_streams.host_last_seen` and the `live_invites` table.
- Error responses for server-side problems (5xx) and unknown routes no longer contain internal details; those are only written to the server log.


## Updates: 18+, usernames, host share, reports and suspension
- Only usernames exist on the platform; `full_name` is no longer sent or accepted (the database column stays and mirrors the username, so older app versions keep working).
- Gifts sent to a **guest**: the host gets 30% (`HOST_SHARE_PERCENT` in `services/gift_service.py`), the guest 70%. Parts of a flower are carried over in `wallets.host_share_remainder`. `flower:new` now also carries `host_id` and `host_diamonds` (the host's total in this live).
- Suspension (admin Users page or Reports page): the account's live ends, its sockets close, and every request answers `403` with `error_code: "account_suspended"` and `reason`.
- Admin API: `GET /admin/api/reports?status=new|suspended|dismissed|all`, `POST /admin/api/reports/<id>/dismiss`, `POST /admin/api/users/<id>/suspend` (`{ "reason" }`), `POST /admin/api/users/<id>/unsuspend`. The overview also returns `new_reports`.
- Deploy: run `flask db upgrade` (new migration `f6a2d9b3c718`).

## Health check

`GET /health` (HEAD also works) returns `200` with `{"success": true, "message": "OK", "data": {"status": "ok"}}`. It needs no sign-in and does not touch the database, so an uptime pinger can call it every few minutes to keep the server awake.
