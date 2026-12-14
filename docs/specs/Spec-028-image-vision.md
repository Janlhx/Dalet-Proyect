# Spec-028 · Dalet sees images (cheap vision with DeepSeek)

**Status:** Implemented v1 (2026-12-14) · **Day:** Extra, Mon Dec 14 · **Owner:** Claude · **Branch:** `spec-028-image-vision`

## Problem
When someone sends Dalet a screenshot ("mira mi play", a meme, a beatmap result), she can't see it.

The code already collected image URLs in `handlers/dalet_nlpchat.py`, but the only way to read them was `_get_images_description()`, which called **Gemini Vision** to write a 40-word caption. Gemini has no key in production, so the step silently returned `""` and she answered blind. The load balancer still routed every message with an image to Gemini first (`imgs=True` in the logs).

There were two more problems:
- **Proactive mode also collected attachments.** If Gemini had a key, a channel in proactive mode would have paid for every image anyone posted.
- **No daily limit specific to images.** Only the token budget (Spec-017) applied.

DeepSeek now accepts images in the model Dalet already uses for chat (`deepseek-flash`, OpenAI-style Chat Completions, see <https://api-docs.deepseek.com/guides/vision/>). This removes the extra "describe" call: the image goes straight into the same request that writes her reply.

## Cost
- Images are billed as normal input tokens. One image costs at most **1024 tokens**.
- With `detail: "low"` DeepSeek downscales the image to 512x512 before reading it.
- Input price for `deepseek-flash` (cache miss): $0.15 per 1M tokens off-peak, $0.30 peak. So one image costs at most about **$0.0003**. 40 images in one day cost about **1 cent**.
- Images are counted inside `usage.prompt_tokens`, so they already count against the Spec-017 token budget (`AI_DAILY_TOKENS_PER_SERVER` and `AI_DAILY_TOKENS_PER_USER`) with no extra code.

## Changes
1. **Only when she is addressed.** Images are collected only when the addressing cascade (Spec-026, `services/persona/addressing.py`) says the message is for her (`is_direct_mention=True`). In proactive turns the handler sends no images, and `NLPService.generate_reply` also drops them when `is_proactive=True` (two locks).
2. **Where images come from:** attachments of the message (`image/*` content type, or `.png .jpg .jpeg .gif .webp`), `embed.image` of the same message, and, only if the message has none, the attachments of the message it replies to. Duplicates removed.
3. **Per-message limits** (`services/nlp/vision.py`):
   - `AI_VISION_MAX_IMAGES` (default `1`, hard cap `3`): images read per message.
   - `AI_VISION_MAX_BYTES` (default `5000000`, 5 MB): bigger attachments are skipped before downloading (Discord gives `attachment.size`), and the download is cut if it grows past the limit.
4. **Daily image caps** (in `services/ai_budget.py`, `0` = no limit):
   - `AI_DAILY_IMAGES_PER_USER` (default `10`, summed over all servers).
   - `AI_DAILY_IMAGES_PER_SERVER` (default `40`).
   - Servers in `AI_UNLIMITED_SERVERS` skip them.
   - Counted only when DeepSeek actually answered with the image. Persisted in the existing `AiUsageDaily` table with `Kind = 'img_user'` / `'img_server'` (`Requests` = images, `Tokens` = 0), so restarts don't reset them. No schema change.
5. **How the image is sent.** Dalet downloads the image herself (with the existing anti-SSRF guard `is_safe_public_url`, 5 s timeout, no redirects) and sends it as a base64 `data:` URL with `detail` from `AI_VISION_DETAIL` (default `low`). Why not just pass the Discord URL: Discord CDN links are signed and can expire, and downloading lets us enforce the size limit and check that the bytes really are an image (magic bytes for JPEG, PNG, GIF, WebP).
6. **DeepSeek message format.** When there are images, the user message `content` becomes a list: one `text` block (the same prompt as before) plus one `image_url` block per image. The system message stays text. If DeepSeek asks for tools, the second call reuses the same messages, so the image is billed twice in that case (still under 1 cent).
7. **Routing.** `_select_provider` sends messages with images to **DeepSeek** first (it is the only provider here that sees them). Gemini is no longer the vision route. `_get_images_description()` (Gemini caption) is removed.
8. **Honest fallbacks.** If DeepSeek is down and Groq/OpenRouter answer, or the daily cap is reached, the prompt says so (`[IMAGEN NO VISTA]`) and she answers in her voice that she can't see it right now, instead of pretending.
9. **Kill switch.** `AI_VISION_ENABLED=0` turns image reading off without a deploy of code.
10. **Privacy.** Images are not stored anywhere (not in memory tables, not on disk). `PrivacyService.forget_user()` also deletes the user's `img_user` rows. The privacy policy says images sent to her are passed to the AI provider to read and not stored.
11. **Docs sync.** `/help` chat category (EN + ES), changelog entry, README, README_ES, `.env.example`.

## Acceptance criteria
- A mention with one image builds a DeepSeek request whose user `content` has a `text` block and an `image_url` block with `detail: "low"`.
- A proactive turn never downloads or sends an image.
- After `AI_DAILY_IMAGES_PER_USER` images, the next image is not sent and the prompt carries the "not seen" note.
- Images over `AI_VISION_MAX_BYTES`, non-image bytes, and private/internal URLs are skipped.
- `pytest tests/ -v` green.

## Out of scope
- Image moderation or scanning (removed on purpose in Spec-026; moderation is frozen).
- Animated GIF frames beyond what DeepSeek reads, videos, stickers, Tenor/Giphy embeds (those are videos).
- Remembering what an image showed in L1-L3 memory.
