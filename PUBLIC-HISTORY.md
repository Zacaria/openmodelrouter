# Public source history

This repository started with a signed, metadata-redacted source snapshot derived
from the accepted R15 code. It does not contain the original private Git history.
The commit "Public source sync" of December 2026 brought the then current code in
the same way: one snapshot, no private history. Since then, this repository is the
working repository of the project.

Machine paths and LAN hosts were replaced with illustrative values or defaults on
loopback. Internal experiments, host evidence and review records of the first
snapshot are no longer in the tree. Third-party notices and synthetic fixtures
remain.

Release packages up to 0.3.5 were built from commits of the private history. Their
`sourceCommit` values (`site/releases/`) cannot be resolved here, and this source is
not evidence that those packages were built from these exact bytes.
