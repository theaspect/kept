// Text in pictures' part of a message card (D214): the text read in a picture or a video's frames, the best reading
// with the other engines' folded inside (D090, D094).
export const parts = ({ html }) => ({
  'file-text': r => html`<details class="picture-text"><summary>📝 Text in the ${r.where}${
  r.by ? ` · ${r.by}` : ''}${r.others.length ? ` · ${r.others.length} more reading${r.others.length > 1 ? 's' : ''}` : ''}</summary>${
  r.text ? html`<div class="text">${r.text}</div>` : html`<div class="muted">${r.by || 'the best engine'} found no text</div>`}${
  r.others.map(o => html`<details class="other"><summary>also read by ${o.by}</summary><div class="text">${o.text}</div></details>`)}</details>`,
});
