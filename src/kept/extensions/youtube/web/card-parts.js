// YouTube's part of a message card (D214): the video under its link, or why it cannot be had.
// a length: '4:05', '1:02:09'
const clock = s => (s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}` : `${Math.floor(s / 60)}`)
  + `:${String(s % 60).padStart(2, '0')}`;

export const parts = ({ html, video }) => ({
  // a linked YouTube video, downloaded with yt-dlp (D202): the player under its title, channel, length and height
  'capture:youtube': (p, card) => html`<div class="linked-post youtube" title="downloaded from YouTube on ${p.day}"><div class="linked-head">▶️ <a
    href=${p.url} target="_blank" rel="noopener noreferrer" title="open it on YouTube">${p.title || 'YouTube video'}</a>${
    [p.channel, p.seconds ? clock(p.seconds) : '', p.height ? `${p.height}p` : ''].filter(Boolean).map(w => ` · ${w}`).join('')}</div>${
    video({url: p.file, width: p.width || undefined, height: p.height || undefined}, card && card.files)}</div>`,
  'capture:youtube-gone': p => html`<div class="capture none" title=${p.url}>▶️ The YouTube video cannot be had: ${p.why} (checked on ${p.day})</div>`,
});
