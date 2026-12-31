// <kept-otherdisk-guide>: the guide to putting the stored files on another disk, a NAS (D256, D257), inside Settings,
// Data and models. Each step says what to do on the NAS or in Windows, its commands filled in from what the user types
// (the NAS's address, port, user, share), to copy; a step kept can check has a Check button, its answer said in words
// (/api/otherdisk/check). kept never edits ~/.ssh or the NAS: it shows the texts, the user runs them.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { linked } from '@kept/places.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/input/input.js';
import 'webawesome/components/copy-button/copy-button.js';

const NAMES = ['media.elsewhere', 'media.ssh_client', 'media.ssh_host', 'media.ssh_folder'];
const KEPT_KEY = 'id_ed25519_kept_nas';

class KeptOtherDiskGuide extends LitElement {
  static properties = {
    saved: { state: true }, checks: { state: true }, running: { state: true },
    nas: { state: true }, port: { state: true }, user: { state: true }, share: { state: true }, open: { state: true },
  };

  static styles = css`
    :host { display: block; }
    details > summary { cursor: pointer; font-weight: 600; margin: 6px 0; }
    ol { padding-left: 22px; margin: 8px 0; }
    li { margin: 0 0 16px; line-height: 1.5; }
    li h4 { margin: 0 0 4px; font-size: 15px; }
    .muted { color: var(--muted); font-size: 13px; }
    pre { position: relative; background: var(--bg, #f6f7fb); border: 1px solid var(--line); border-radius: 8px;
      padding: 8px 40px 8px 10px; white-space: pre-wrap; word-break: break-all; font-size: 12.5px; margin: 6px 0; }
    pre wa-copy-button { position: absolute; top: 4px; right: 4px; }
    .fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; margin: 8px 0; }
    .check { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 6px; }
    .ok { color: var(--ok); } .bad { color: var(--danger); } .warn { color: #b07800; }
    code { font-size: 12.5px; }
  `;

  constructor() {
    super();
    this.checks = {};
    this.running = '';
    this.nas = '192.168.1.10';
    this.port = '22';
    this.user = 'you';
    this.share = 'kept';
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  async load() {
    const found = await getJSON('/api/settings');
    if (found.error) return;
    const values = {};
    for (const section of found.sections) {
      for (const s of section.settings) if (NAMES.includes(s.name)) values[s.name] = s.state.value || '';
    }
    this.saved = values;
    this.open = !values['media.elsewhere'];  // folded once it is set up
  }

  async check(step) {
    this.running = step;
    const answer = await post('/api/otherdisk/check', { step });
    this.running = '';
    this.checks = { ...this.checks, [step]: answer.error ? { ok: false, said: answer.error } : answer };
  }

  said(step) {
    const found = this.checks[step];
    if (!found) return nothing;
    const kind = !found.ok ? 'bad' : found.warn ? 'warn' : 'ok';
    return html`<span class=${kind}>${found.ok ? (found.warn ? '⚠ ' : '✓ ') : '✗ '}${linked(found.said)}</span>`;
  }

  button(step, label) {
    return html`<div class="check"><wa-button size="s" appearance="outlined" ?loading=${this.running === step}
      @click=${() => this.check(step)}>${label}</wa-button>${this.said(step)}</div>`;
  }

  code(text) {
    return html`<pre>${text}<wa-copy-button .value=${text}></wa-copy-button></pre>`;
  }

  field(label, prop, placeholder) {
    return html`<wa-input size="s" label=${label} .value=${this[prop]} placeholder=${placeholder}
      @input=${e => { this[prop] = e.target.value.trim(); }}></wa-input>`;
  }

  render() {
    if (!this.saved) return nothing;
    const s = this.saved;
    const nas = this.nas || 'NAS';
    const user = this.user || 'you';
    const port = this.port || '22';
    const share = this.share || 'kept';
    const volumePath = `/volume1/${share}`;
    const home = `/volume1/homes/${user}`;
    const at = port === '22' ? `${user}@${nas}` : `-p ${port} ${user}@${nas}`;
    const script = [
      '#!/bin/sh',
      "case \"$SSH_ORIGINAL_COMMAND\" in",
      '  *..*|*\\;*|*\\|*|*\\&*|*\\`*|*\\$*) echo "refused" >&2; exit 1 ;;',
      `  "sha256sum ${volumePath}/"*) exec $SSH_ORIGINAL_COMMAND ;;`,
      '  *) echo "only sha256sum of kept\'s files" >&2; exit 1 ;;',
      'esac',
    ].join('\n');
    const config = [
      'Host kept-nas',
      `    HostName ${nas}`,
      `    Port ${port}`,
      `    User ${user}`,
      `    IdentityFile ~/.ssh/${KEPT_KEY}`,
      '    IdentitiesOnly yes',
      '    LogLevel ERROR',
    ].join('\n');
    return html`<details ?open=${this.open} @toggle=${e => { this.open = e.target.open; }}>
      <summary>The guide: setting up the other disk</summary>
      <p class="muted">Now: ${s['media.elsewhere'] ? html`<code>${s['media.elsewhere']}</code>` : 'no other disk'};
        ${s['media.ssh_host'] ? html`copies checked over SSH on <code>${s['media.ssh_host']}</code>` : 'copies read back'}.
        ${linked('The values are set in Settings > Media storage.')}</p>
      <p class="muted">Type your NAS's details: the commands below fill themselves in.</p>
      <div class="fields">
        ${this.field('NAS address', 'nas', '192.168.1.10')}
        ${this.field('SSH port', 'port', '22')}
        ${this.field('Your NAS user', 'user', 'you')}
        ${this.field('Share name', 'share', 'kept')}
      </div>
      <ol>
        <li><h4>A share on the NAS</h4>
          Synology: Control Panel > Shared Folder > Create. Name <code>${share}</code>, on its volume; tick the Recycle
          Bin, for administrators only; turn on the data checksum (offered on Btrfs); no share encryption (the NAS would
          ask for its key after each restart, and the files would be away until then); compression off (pictures and
          videos are compressed already). Then read and write for <code>${user}</code>, no access for anyone else.
          QNAP: Control Panel > Shared Folders > Create, the same choices. Another NAS: a share your user can read and
          write.
          <div class="muted">In Windows it is <code>\\\\${nas}\\${share}</code>; on the NAS, <code>${volumePath}</code>
            (Synology's first volume).</div></li>
        <li><h4>Reachable from this PC</h4>
          Open <code>\\\\${nas}\\${share}</code> in Explorer once, enter your NAS user and password, and tick
          <b>Remember my credentials</b>: kept runs as you and uses them. Then put <code>\\\\${nas}\\${share}</code>
          into ${linked('Settings > Media storage')}, Stored files on another disk.
          ${this.button('reach', 'Check: write, read and remove a file there')}</li>
        <li><h4>Checking copies on the NAS itself (optional, faster on Wi-Fi)</h4>
          Each copy's SHA-256 is then worked out on the NAS and only the hash comes back; without it, each copy is read
          back over the network.
          <ol type="a">
            <li><b>An SSH program:</b> any will do, they all read the same <code>~/.ssh</code>; kept uses the one that
              typing <code>ssh</code> starts. None yet (PowerShell says <code>ssh</code> is not recognized): turn on
              Windows' own in Settings > System > Optional features > Add a feature > <b>OpenSSH Client</b> > Add, or in
              PowerShell opened as administrator:
              ${this.code('Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0')}
              then open a new PowerShell window.</li>
            <li><b>SSH on the NAS:</b> Synology: Control Panel > Terminal & SNMP > Enable SSH service (DSM 7 lets
              only administrators in), and Control Panel > User & Group > Advanced > Enable user home service.</li>
            <li><b>A key for kept alone</b> (no passphrase: kept runs unattended; the script below limits it):
              ${this.code(`ssh-keygen -t ed25519 -f "$env:USERPROFILE\\.ssh\\${KEPT_KEY}" -C "kept"`)}
              <span class="muted">Later told "UNPROTECTED PRIVATE KEY FILE" (Windows' own client wants the key readable by
              you alone):</span>
              ${this.code(`icacls "$env:USERPROFILE\\.ssh\\${KEPT_KEY}" /inheritance:r /grant:r "$($env:USERNAME):F"`)}</li>
            <li><b>The key onto the NAS</b> (asks your NAS password once):
              ${this.code(`type "$env:USERPROFILE\\.ssh\\${KEPT_KEY}.pub" | ssh ${at} "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"`)}
              <span class="muted">Still asked for a password afterwards: on the NAS, <code>chmod 755 ${home}</code>.</span></li>
            <li><b>Let that key only hash kept's files.</b> On the NAS, save this as <code>${home}/kept-hash.sh</code>
              and run <code>chmod 700 ${home}/kept-hash.sh</code>:
              ${this.code(script)}
              Then, in <code>~/.ssh/authorized_keys</code>, start the line ending in <code>kept</code> with:
              ${this.code(`command="${home}/kept-hash.sh",restrict `)}
              <span class="muted"><code>ls -l ${home}/kept-hash.sh</code> must show <code>-rwx------</code> (no
              <code>+</code>): a script others can change would let them run anything as you.</span></li>
            <li><b>A name for the NAS:</b> add to <code>%USERPROFILE%\\.ssh\\config</code>:
              ${this.code(config)}</li>
            <li><b>Tell kept:</b> in ${linked('Settings > Media storage')}: the host <code>kept-nas</code>, the folder as
              the NAS sees it <code>${volumePath}</code>.
              ${this.button('ssh', 'Check: hash a file on the NAS, and the key refusing anything else')}</li>
          </ol></li>
        <li><h4>Moving</h4>
          ${linked('Settings > Media storage')}: which files move, where new downloads land, the speed cap. The move
          starts with the next background run, one checked file at a time, the biggest first; its circle on the run's
          strip is 🗄 Other disk. While the NAS is away it waits, and goes on when it answers.</li>
      </ol>
    </details>`;
  }
}

customElements.define('kept-otherdisk-guide', KeptOtherDiskGuide);
