# Show GIF Captcha in Manual Verification

## Goal

When a Telegram group verification uses an animated GIF captcha with candidate answer buttons, the manual verification conversation must display the GIF/media so a human can choose the correct answer without opening Telegram separately.

## What I Already Know

* User reported a bulk-join group verification where the manual handling page showed candidate buttons but no captcha image.
* The original Telegram verification message uses a flashing GIF captcha.
* Without the GIF/media preview, human operators cannot reliably choose among buttons such as `P6HK`, `VHPO`, `42X5`, `AJXZ`.
* Backend creates manual verification conversations in `backend/app/group_verification_runtime.py` and stores `verification_media` on `conversation_messages`.
* Frontend `frontend/src/App.tsx` already parses `message.verification_media` and renders image `data_url` values for verification messages.
* Existing media payload logic only stores media whose MIME starts with `image/`, bounds payload size with `MAX_VERIFICATION_MEDIA_BYTES`, and returns empty media on download failure.
* Telegram GIFs may arrive as document/animation media with MIME such as `image/gif` or another document-like media shape, so the issue likely sits in media MIME/download handling, size handling, or payload construction rather than basic frontend rendering.

## Assumptions

* Manual verification should display the animated captcha itself when available, not only text and buttons.
* Existing `data:` URL rendering in the chat console should be reused if possible.
* AI auto-solving animated GIFs can be handled separately unless it is cheap and safe to pass the same media to the existing vision path.

## Requirements

* Preserve and display Telegram GIF/animated image captcha media in manual verification conversations.
* Keep the existing candidate callback button behavior unchanged.
* If media cannot be displayed, show a clear unavailable/skipped reason so the operator knows why the captcha is missing.
* Keep media payload bounded to avoid storing very large files in SQLite.
* Cover both group verification messages and bot private verification messages where the same media helper path is used.
* MVP scope is manual visibility only; animated GIF OCR/AI frame extraction is intentionally excluded.

## Acceptance Criteria

* [ ] A group verification message containing a GIF captcha produces a `verification_media` payload visible in the manual conversation.
* [ ] The chat console renders the GIF/media above the candidate buttons.
* [ ] Oversized GIF/media produces a visible unavailable/skipped note instead of silently disappearing.
* [ ] Existing static image captcha behavior still works.
* [ ] Existing verification button click flows still work.
* [ ] Backend tests cover GIF media payload preservation or skipped-state behavior.

## Definition of Done

* Tests added/updated where appropriate.
* Relevant backend/frontend checks pass or any inability to run them is documented.
* Behavior is documented in the task notes if implementation reveals Telegram-specific constraints.

## Out of Scope

* Full animated GIF OCR/AI auto-solving is not included.
* Extracting a static GIF frame for AI recognition is not included.
* Redesigning the whole manual verification UI is not included.
* Removing the fallback instruction to check the original Telegram message is not included.

## Decision (ADR-lite)

**Context**: Operators cannot complete GIF captcha verifications when the manual page shows only candidate buttons and text.

**Decision**: Fix the media preservation/display path for manual verification first, without adding GIF OCR or frame extraction.

**Consequences**: This provides a reliable human fallback with smaller implementation risk. AI auto-solving for animated captchas remains a future enhancement.

## Technical Notes

* `backend/app/group_verification_runtime.py:_build_verification_media_payload` currently builds bounded media data URLs from the matched verification message.
* `backend/app/group_verification_runtime.py:_verification_media_mime` checks `message.file.mime_type`, `message.media.document.mime_type`, and falls back to `image/jpeg` for photos.
* `backend/app/api.py:_bot_message_verification_media_payload` uses the same MIME helper for proxied bot private-chat verification media.
* `frontend/src/App.tsx` lines around the verification message rendering parse `verification_media` and render items where `item.data_url && item.type === "image"`.
* Existing tests in `backend/tests/test_bot_verification_link_detection.py` cover static media, oversized media, unavailable media, and updates for bot private messages.

## Open Questions

* None for MVP.
