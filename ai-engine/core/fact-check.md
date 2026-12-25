# Fact-Checking Instructions

Before a GitHub Radar post can be approved, verify every factual statement.

## Verification rules

- Repository identity and URL must match the candidate.
- Describe the purpose using the repository's own documentation.
- Mention a feature only if it is documented in the README, official docs, or source code inspected for this task.
- Mention a programming language only if repository metadata supports it.
- Mention a license only if the license metadata or license file supports it.
- Mention stars, forks, release dates, or last-update dates only when a current value and observation time are supplied.
- Do not turn a README claim into an independently verified performance or security guarantee.
- Do not describe a project as free, open source, production-ready, secure, popular, or actively maintained without adequate evidence.
- Do not invent installation steps or claim that installation was tested.
- Do not use stale counts as current statistics.

## Evidence labels

Classify each claim internally as:
- VERIFIED: directly supported by an official repository source or supplied GitHub metadata.
- INFERENCE: a cautious interpretation of verified facts; phrase it as an assessment, not a fact.
- UNKNOWN: not established by the available evidence; omit it or explicitly qualify it.

## Final gate

If the repository URL is missing or inconsistent, reject the post.
If the central description cannot be verified, reject the post.
If a claim cannot be supported, remove or qualify that claim before approval.
