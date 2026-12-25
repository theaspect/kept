// Whisper's part of a message card (D214): what is said in its videos and voice messages, one per language heard.
export const parts = ({ html }) => ({
  heard: h => html`<details class="picture-text"><summary>🗣 What is said${
    h.language ? ` · ${h.language}` : ''} (Whisper)</summary><div class="text">${h.text}</div></details>`,
});
