# TDLib drops the video of "photo" link previews (x.com posts)

Report for the TDLib developers; the fix we apply locally is `tdlib-photo-preview-keeps-video.patch` beside this file.
Reported upstream on 2026-12-14 as https://github.com/tdlib/td/issues/3835 (from @theaspect). Drop the patch once
TDLib fixes this.
The same change on upstream master: https://github.com/theaspect/td/commit/9c0cc5a (fork `theaspect/td`, branch
`photo-preview-keeps-video`), linked from the issue; pull request https://github.com/tdlib/td/pull/3836 (2026-12-14).

**TDLib:** 1.8.71 (tag `v1.8.71`, commit `b04fce43724cbbe58646f8a1966bb8fc9c3c2a6d`), Windows, JSON interface.

**What happens.** For x.com posts with a video, the server sends a `webPage` of type `"photo"` that carries the
video as its `document`. Telegram Desktop plays that video in the preview. TDLib instead returns
`linkPreviewTypePhoto` with only the photo, and logs:

```
Receive wrong document for https://x.com/<user>/status/<id>/video/1?s=52
```

The video is unreachable through the TDLib API: neither the message's `link_preview` nor `getLinkPreview` on the
same URL returns it.

**Where.** `td/telegram/WebPagesManager.cpp`, `WebPagesManager::get_link_preview_type`, the non-embedded branch:

```cpp
if (web_page->type_ == "photo" || (is_generic && web_page->document_.is_empty() && !web_page->photo_.is_empty())) {
  LOG_IF(ERROR, !web_page->document_.is_empty()) << "Receive wrong document for " << web_page->url_;
  auto photo = get_photo_object(td_->file_manager_.get(), web_page->photo_);
  ...
  return td_api::make_object<td_api::linkPreviewTypePhoto>(std::move(photo));
```

**Expected.** The same as Telegram's apps: a video preview with the photo as its cover.

**Fix we use** (inside that branch, before the `LOG_IF`):

```cpp
if (web_page->document_.type == Document::Type::Video) {
  auto video = td_->videos_manager_->get_video_object(web_page->document_.file_id);
  if (video != nullptr) {
    return td_api::make_object<td_api::linkPreviewTypeVideo>(
        std::move(video), get_photo_object(td_->file_manager_.get(), web_page->photo_),
        get_video_start_timestamp(web_page->url_));
  }
}
if (web_page->document_.type == Document::Type::Animation) {
  auto animation = td_->animations_manager_->get_animation_object(web_page->document_.file_id);
  if (animation != nullptr) {
    return td_api::make_object<td_api::linkPreviewTypeAnimation>(std::move(animation));
  }
}
```

With it, the same message's preview arrives as `linkPreviewTypeVideo` (cover photo included), the video downloads,
and the log line no longer appears. Possibly worth checking: the `video` object came with width and height 320 and
duration 0 for a 2-minute portrait clip, so the document's video attributes may be missing in this case.
