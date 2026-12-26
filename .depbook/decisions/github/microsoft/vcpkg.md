+++
versions = ["d7174ea7ca8398c3aa270ce7d8e48470913fd71b"]
scope = "tool"
status = "approved"
date = 2026-12-26
[early]
"d7174ea7ca8398c3aa270ce7d8e48470913fd71b" = "approved 2026-12-14 before it was 14 days old (Q4)"
[accepted]
"GHSA-p322-v6vw-vrq9" = { versions = ["d7174ea7ca8398c3aa270ce7d8e48470913fd71b"], reason = "not affected: at d7174ea the Windows OpenSSL portfile no longer sets openssldir; 3.5.10 is the move back to LTS 3.5, after the 3.6.1#3 fix (Q240)" }
+++
A local clone pinned to one commit (`third_party/vcpkg`) builds OpenSSL, zlib and gperf for TDLib: TDLib's documented
Windows route. Its Vulkan ports serve whisper.cpp and llama.cpp (see `generic:vulkan-build-pieces`).

- **Approved 2026-12-14 (Q4), this commit or a later one,** before the two-week rule allowed (it passed on
  2026-12-16). A later commit gets the age check and a look at what it changes in the ports we use.


Moved from ALLOWLIST.md on 2026-12-26 (Q228): the user's earlier yes, recorded again here.
