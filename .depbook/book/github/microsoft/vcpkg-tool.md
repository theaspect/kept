+++
repository = "https://github.com/microsoft/vcpkg-tool"
registry = ""
feeds = []
publisher = "Microsoft"
license = "MIT"
reviewed = "2026-11-30"
checked = 2026-12-14
+++
`vcpkg.exe`. Release `2026-11-30` published 2026-11-30T19:47Z.

- vcpkg's metadata pins SHA-512 sums for the macOS and Linux binaries but **not for Windows**: `bootstrap-vcpkg.bat`
  downloads `vcpkg.exe` unverified, relying on HTTPS and Microsoft's Authenticode signature.
