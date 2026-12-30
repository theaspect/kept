// X's parts of a message card (D214): a linked post's thread and its video's captions, drawn by their types.
export const parts = ({ html, linkPreview }) => ({
  'capture:thread': (p, card) => html`<details class="thread" open><summary>🧵 Thread · ${p.posts.length} posts by @${p.who}</summary>${
    p.posts.map(post => post.this
      ? html`<div class="thread-post this"><div class="linked-head">${post.when} · this post</div></div>`
      : html`<div class="thread-post"><div class="linked-head"><a href=${post.url} target="_blank" rel="noopener">${post.when}</a>${
        post.elsewhere ? html` · <a href=${post.elsewhere} title="this post is archived apart too: its message">also in kept ›</a>` : ''}</div>${
        post.preview ? linkPreview(post.preview, card) : html`<div class="text">${post.text}</div>`}</div>`)}</details>`,
  'capture:captions': p => p.tracks.map(t => html`<details class="picture-text"><summary>💬 Captions · ${t.label}</summary><div class="text">${t.text}</div></details>`),
});
