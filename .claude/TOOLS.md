# Tools

Which tool answers which question. Missing one when it would clearly help? Say so once and carry on with the next
best tool: never install without asking (CLAUDE.md §Dependencies).

| Question | Tool | Not for |
| --- | --- | --- |
| Where does X live / how does Y work? (location unknown) | jbcontext | exhaustive lists: it ranks, it can miss |
| Every occurrence of a name or literal | Grep tool (ripgrep, built in) | multi-line call shapes |
| What fields does a TDLib object or method have? | `td_api.tl` at the built tag (`third_party/td/td/generate/scheme/td_api.tl`), or https://core.telegram.org/tdlib/docs/td__api_8h.html | the MTProto schema: TDLib reshapes it |
| What does the raw MTProto object look like? | https://core.telegram.org/schema and `core.telegram.org/constructor/<name>` | TDLib field names |
| Known advisories for a version | OSV: `POST https://api.osv.dev/v1/querybatch` (ecosystem `GIT` with the repo URL and tag, or `{"commit": "<sha>"}`) | Dependabot's alerts alone; OpenSSL: also openssl-library.org/news/vulnerabilities |
| Which versions a vcpkg commit pins | `versions/baseline.json` at that commit on raw.githubusercontent.com | the vcpkg website: it shows master |
| Release dates on GitHub | `curl https://api.github.com/repos/<owner>/<repo>/commits/<sha>` or `/releases/tags/<tag>` | — |

## OSV: advisories for a version

```bash
curl -s -X POST https://api.osv.dev/v1/querybatch -d '{"queries":[
  {"package":{"ecosystem":"GIT","name":"https://github.com/madler/zlib"},"version":"v1.4"},
  {"commit":"b04fce43724cbbe58646f8a1966bb8fc9c3c2a6d"}]}'
```

`{}` per query means no known advisories. For a hit, read it (`GET https://api.osv.dev/v1/vulns/<id>`) and recommend
raising, excluding or accepting it.

## Visual Studio's tools

Not on the PATH. CMake 3.31.6 and Ninja live under
`C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\`; MSVC 14.44
needs a developer environment (`VsDevCmd.bat -arch=amd64` or `vcvars64.bat`). Windows SDK 10.0.22621 and 10.0.26100
are installed.
